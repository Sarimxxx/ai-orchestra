"""A finished run's branch: what it changed, and merging it into the project.

A run commits only in its own worktree, on its own ``orchestra/<id>-…`` branch; the
project's checkout never changes by itself. Merging is the one step that writes to the
person's branch, so :func:`merge` refuses unless the run is done, the checkout is clean
and still on the branch the person agreed to merge into, and it never pushes. Work that
nothing checked (ADR 0015) needs a second, separate agreement.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.workspace import git, has_uncommitted_changes

#: A longer diff is cut here; the window says so and names the git command to see it all.
DIFF_LIMIT = 400_000
DIRTY = "the project has uncommitted changes: commit or stash them, then merge"


@dataclass(frozen=True, slots=True)
class RunBranch:
    run_id: int
    repo: Path
    branch: str
    base: str
    status: str
    commit: str | None
    merged: str | None
    #: What backs the result; ``None`` for a run from before this was recorded.
    proof: str | None = None
    #: The commit that ``proof`` is about.
    proof_commit: str | None = None


@dataclass(frozen=True, slots=True)
class RunDiff:
    branch: RunBranch
    #: ``git diff --stat`` of the run's work.
    stat: str
    diff: str
    truncated: bool
    #: The commit that was compared with the run's base.
    head: str = ""

    @property
    def proof(self) -> str | None:
        """What backs this diff: nothing known if the branch has moved since the run."""
        return self.branch.proof if self.head == self.branch.proof_commit else None


@dataclass(frozen=True, slots=True)
class MergeTarget:
    """Where :func:`merge` would merge: shown to the person before they agree."""

    branch: RunBranch
    into: str
    clean: bool
    #: The branch's commit now: exactly this is merged.
    head: str

    @property
    def proof(self) -> str | None:
        """``None`` too when the branch moved since: the record is about another commit."""
        return self.branch.proof if self.head == self.branch.proof_commit else None

    @property
    def unproven(self) -> bool:
        """Nothing checked the result, only tests that the run itself changed did, or nobody
        knows: fail closed."""
        return self.proof in (None, "none", "tests-changed")


def run_branch(store: StateStore, run_id: int) -> RunBranch:
    """Raises ``KeyError`` for an unknown run, ``OrchestraError`` for one with no branch."""
    summary = store.get_run(run_id)
    meta = store.meta(run_id)
    branch, base, repo = meta.get("branch"), meta.get("base"), meta.get("repo")
    if not (branch and base and repo):
        raise OrchestraError(f"run {run_id} has no branch (it did not change files)")
    return RunBranch(
        run_id,
        Path(repo),
        branch,
        base,
        summary.status,
        meta.get("commit") or None,
        meta.get("merged") or None,
        meta.get("proof") or None,
        meta.get("proof.commit") or None,
    )


async def _git_text(repo: Path, *args: str) -> str:
    result = await git(repo, "-c", "core.fsmonitor=false", *args)
    if not result.ok:
        raise OrchestraError(f"git {args[0]} failed: {result.stderr_text.strip()}")
    return result.stdout_text


async def _branch_exists(repo: Path, branch: str) -> bool:
    found = await git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    return found.ok


async def diff(store: StateStore, run_id: int, *, limit: int = DIFF_LIMIT) -> RunDiff:
    """What the run committed on its branch since it started (read-only)."""
    found = run_branch(store, run_id)
    if not await _branch_exists(found.repo, found.branch):
        raise OrchestraError(f"branch {found.branch} no longer exists (cleaned up?)")
    head = (await _git_text(found.repo, "rev-parse", f"refs/heads/{found.branch}")).strip()
    span = (found.base, head, "--")
    stat = await _git_text(found.repo, "diff", "--no-color", "--no-ext-diff", "--stat", *span)
    text = await _git_text(found.repo, "diff", "--no-color", "--no-ext-diff", *span)
    return RunDiff(found, stat.strip(), text[:limit], truncated=len(text) > limit, head=head)


async def _current_branch(repo: Path) -> str:
    result = await git(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    if not result.ok:
        raise OrchestraError("the project is not on a branch (detached HEAD): check one out")
    return result.stdout_text.strip()


async def merge_target(store: StateStore, run_id: int) -> MergeTarget:
    """Check a merge without doing it. Raises when it could never work."""
    found = run_branch(store, run_id)
    if found.status != "done" or found.commit is None:
        raise OrchestraError(
            f"run {run_id} is {found.status} and has no commit: only a finished run with "
            "a commit can be merged"
        )
    if found.merged:
        raise OrchestraError(f"run {run_id} was merged already ({found.merged})")
    if not await _branch_exists(found.repo, found.branch):
        raise OrchestraError(f"branch {found.branch} no longer exists (cleaned up?)")
    into = await _current_branch(found.repo)
    if into == found.branch:
        raise OrchestraError(f"the project has {found.branch} checked out itself")
    head = (await _git_text(found.repo, "rev-parse", f"refs/heads/{found.branch}")).strip()
    return MergeTarget(found, into, not await has_uncommitted_changes(found.repo), head)


def why_unproven(target: MergeTarget) -> str:
    if target.proof == "tests-changed":
        return "it passes only the tests it changed, not the original ones"
    return (
        "nothing checked it (no test ran and no critic reviewed it, or there is no record "
        "about the branch's present commit)"
    )


def merge_message(store: StateStore, found: RunBranch) -> str:
    task = store.meta(found.run_id).get("task", "").strip().splitlines()
    return f"Merge orchestra run {found.run_id}: {task[0][:72] if task else found.branch}"


async def merge(
    store: StateStore, run_id: int, *, into: str, head: str, accept_unproven: bool = False
) -> str:
    """Merge the run's branch into the project's current branch with a merge commit.

    ``into`` and ``head`` are the branch and the run's commit (:class:`MergeTarget`) the
    person agreed to; if either moved since, nothing happens. A dirty checkout is refused (a
    merge could mix the person's unfinished work with the agents'), a conflict is undone with
    ``git merge --abort``, and nothing is pushed. The repository's own git hooks run,
    as on a manual merge. A result nothing checked is refused unless the person agreed
    to exactly that (``accept_unproven``). Returns the new commit's short hash."""
    target = await merge_target(store, run_id)
    found = target.branch
    if target.into != into:
        raise OrchestraError(
            f"the project is on {target.into} now, not {into}: check again before merging"
        )
    if target.head != head:
        raise OrchestraError(
            f"branch {found.branch} moved since you agreed: look at it again before merging"
        )
    if not target.clean:
        raise OrchestraError(DIRTY)
    if target.unproven and not accept_unproven:
        raise OrchestraError(
            f"run {run_id}: {why_unproven(target)}; read its diff and confirm the merge separately"
        )
    message = merge_message(store, found)
    merged = await git(
        found.repo,
        "-c",
        "core.fsmonitor=false",
        "merge",
        "--no-ff",
        "--no-edit",
        "-m",
        message,
        target.head,
    )
    if not merged.ok:
        await git(found.repo, "merge", "--abort")
        detail = (merged.stderr_text or merged.stdout_text).strip()
        raise OrchestraError(f"merge failed and was undone: {detail}")
    sha = (await _git_text(found.repo, "rev-parse", "--short", "HEAD")).strip()
    store.set_meta(run_id, "merged", f"{into}@{sha}")
    return sha
