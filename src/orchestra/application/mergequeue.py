"""``orchestra merge RUN…``: merge finished runs one after another and check each result.

Every run was checked alone, on the code from which it started. Two of them can be right each
for itself and wrong together, so here the *merged* code is checked before the person's branch
moves:

1. :func:`prepare` builds the merge commits in git's object store (``git merge-tree``): no
   checkout, no hooks, nothing in the project changes. After every merge the checks run in a
   clean worktree. A run with a conflict, or one that breaks the checks, is left out and the
   next one goes on without it.
2. The caller shows the :class:`Queue` to the person and asks.
3. :func:`land` moves the person's branch forward to exactly the commit that was checked. If
   the branch, the checkout or a run changed meanwhile, nothing happens. Nothing is pushed.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from orchestra import originals, project, scope
from orchestra.application import branches
from orchestra.checks import Check
from orchestra.core.config import Settings
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.guard import visible
from orchestra.workspace import (
    VerifyResult,
    Workspace,
    base_copy,
    git,
    has_uncommitted_changes,
    mixed_tree,
    no_hooks,
    set_up,
    tree_changes,
    tree_entries,
    verify,
    workspace_tree,
)

#: ``merged``: goes in. The others stay out: ``conflict``, ``broken`` (the checks fail).
Fate = Literal["merged", "conflict", "broken"]
#: What the checks said about the merged code. ``tests-changed``: they pass only with tests or
#: runner settings that these runs changed. ``failed-before``: red, but only as without the run.
#: ``files-changed``: they pass, but on files that a check or the setup rewrote.
Outcome = Literal["passed", "tests-changed", "files-changed", "no-tests", "failed-before", "failed"]
Emit = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class Step:
    """What became of one run."""

    target: branches.MergeTarget
    fate: Fate
    #: The files in conflict, or the tests that fail.
    detail: str = ""
    #: The merge commit, if it goes in.
    commit: str | None = None
    outcome: Outcome | None = None

    @property
    def run_id(self) -> int:
        return self.target.branch.run_id


@dataclass(slots=True)
class Queue:
    #: The record of this merge in the history.
    merge_id: int
    repo: Path
    into: str
    #: Where the person's branch stood.
    start: str
    #: What it would move to; :attr:`start` if nothing goes in.
    head: str
    steps: list[Step] = field(default_factory=list)

    @property
    def merged(self) -> list[Step]:
        return [step for step in self.steps if step.fate == "merged"]

    @property
    def left_out(self) -> list[Step]:
        return [step for step in self.steps if step.fate != "merged"]

    @property
    def outcome(self) -> Outcome | None:
        """The checks of the final code."""
        return self.merged[-1].outcome if self.merged else None

    @property
    def doubts(self) -> list[str]:
        """Why the result is not proven: each needs the person's separate agreement."""
        found = [
            f"run {step.run_id}: {branches.why_unproven(step.target)}"
            for step in self.merged
            if step.target.unproven
        ]
        if any(step.outcome == "tests-changed" for step in self.merged):
            found.append("the merged code passes only the tests that these runs changed")
        if any(step.outcome == "files-changed" for step in self.merged):
            found.append("the checks or the setup rewrite files, so they passed on other code")
        if self.outcome == "no-tests":
            found.append("no test ran on the merged code")
        if self.outcome == "failed-before":
            found.append(f"the checks fail on {self.into} already, so they prove nothing")
        return found


async def prepare(
    settings: Settings, store: StateStore, run_ids: Sequence[int], *, emit: Emit = lambda _: None
) -> Queue:
    """Merge and check ``run_ids`` in this order without touching the project. A race or an
    escalation stands for its winner. Raises if one of them can never be merged."""
    targets = await _targets(store, run_ids)
    repo, into = targets[0].branch.repo, targets[0].into
    start = await _text(repo, "rev-parse", "HEAD")
    merge_id = store.start_run("merge")
    try:
        ids = ",".join(str(target.branch.run_id) for target in targets)
        for key, value in {"repo": str(repo), "runs": ids, "into": into, "start": start}.items():
            store.set_meta(merge_id, key, value)
        store.set_meta(merge_id, "task", f"merge runs {ids} into {into}")

        def say(line: str) -> None:
            emit(line)
            store.add_event(merge_id, line)

        queue = Queue(merge_id, repo, into, start, start)
        await _Checker(settings, store, queue, say).go(targets)
        store.set_meta(merge_id, "candidate", queue.head if queue.merged else "")
        store.set_meta(merge_id, "outcome", queue.outcome or "")
    except BaseException as exc:
        stopped = not isinstance(exc, Exception) or store.cancel_requested(merge_id)
        store.close_run(merge_id, "cancelled" if stopped else "failed")
        raise
    return queue


async def _targets(store: StateStore, run_ids: Sequence[int]) -> list[branches.MergeTarget]:
    if not run_ids:
        raise OrchestraError("name at least one run to merge")
    chosen = [_winner(store, run_id) for run_id in run_ids]
    if len(set(chosen)) != len(chosen):
        raise OrchestraError("the same run is named twice")
    targets = [await branches.merge_target(store, run_id) for run_id in chosen]
    if len({target.branch.repo for target in targets}) > 1:
        raise OrchestraError("these runs belong to different projects: merge them separately")
    if not targets[0].clean:
        raise OrchestraError(branches.DIRTY)
    for target in targets:
        there = await git(target.branch.repo, "merge-base", "--is-ancestor", target.head, "HEAD")
        if there.ok:
            raise OrchestraError(f"run {target.branch.run_id} is in {target.into} already")
    return targets


def _winner(store: StateStore, run_id: int) -> int:
    mode, meta = store.get_run(run_id).mode, store.meta(run_id)
    if mode.partition(":")[0] not in ("race", "escalate"):
        return run_id
    if not meta.get("winner", "").isdigit():
        raise OrchestraError(f"run {run_id} ({mode}) has no winner to merge")
    return int(meta["winner"])


class _Checker:
    """Builds and checks the queue's commits."""

    def __init__(self, settings: Settings, store: StateStore, queue: Queue, say: Emit) -> None:
        self.settings, self.store, self.queue, self.say = settings, store, queue, say
        self.project = settings.project(queue.repo)
        root = settings.resolved_state_dir() / "worktrees"
        #: Never created itself: it gives the clean copies their name and their base.
        self.space = Workspace(
            queue.repo,
            root / f"merge-{queue.merge_id}",
            "",
            queue.start,
            private=self.project.files,
        )
        self.checks: list[Check] = []
        #: What the checks say about the code without the next run.
        self.last: VerifyResult | None = None
        #: The same for the person's branch as it is, once somebody asked.
        self.begin: VerifyResult | None = None

    async def go(self, targets: Sequence[branches.MergeTarget]) -> None:
        await project.check_files(self.queue.repo, self.project.files)
        self.space.path.parent.mkdir(parents=True, exist_ok=True)
        async with base_copy(self.space) as path:  # before any agent's work is in it
            self.checks = await project.find_checks(self.settings, path, self.queue.repo)
        if not project.configured(self.settings, self.queue.repo):
            # what a run was checked with: `run --verify`, or found before its first edit
            for target in targets:
                own = json.loads(self.store.meta(target.branch.run_id).get("checks", "[]"))
                self.checks += [x for x in map(Check.load, own) if x not in self.checks]
        for target in targets:
            _refuse_cancelled(self.store, self.queue)
            step = await self._one(target)
            self.queue.steps.append(step)
            if step.commit is not None:
                self.queue.head = step.commit
            tail = f": {step.detail}" if step.detail else ""
            self.say(f"run {step.run_id}: {step.outcome or step.fate}{tail}")

    async def _one(self, target: branches.MergeTarget) -> Step:
        run_id, repo, head = target.branch.run_id, self.queue.repo, self.queue.head
        self.say(f"run {run_id}: merging {target.branch.branch} …")
        tree, conflicts = await _merge_tree(repo, head, target.head)
        if tree is None:
            return Step(target, "conflict", _names(conflicts))
        outcome, detail, result = await self._check(tree)
        if outcome == "failed":
            return Step(target, "broken", detail, outcome=outcome)
        message = branches.merge_message(self.store, target.branch)
        commit = await _commit_tree(repo, tree, (head, target.head), message)
        self.last = result
        return Step(target, "merged", detail, commit, outcome)

    async def _check(self, tree: str) -> tuple[Outcome, str, VerifyResult]:
        # also if the run checked this exact code: with other commands, or another setup
        result, rewritten = await self._verify(tree)
        if lost := await self._lost(result):
            return "failed", f"no test ran any more: {_names(lost)}", result
        if result.proven and rewritten:
            return "files-changed", _names(rewritten), result
        if result.proven:
            changed = await self._needs_changed_tests(tree, result)
            return ("tests-changed" if changed else "passed"), _names(changed), result
        if result.skipped or result.nothing_ran:
            return "no-tests", "", result
        if broken := result.broken:
            raise OrchestraError(f"the checks cannot run: {broken}")
        failed = _names([failure.test for failure in result.failures] or result.failed)
        self.say("the checks fail: comparing with the code before this merge …")
        before = self.last or await self._at_start()
        if self._as_before(result, before):
            return "failed-before", failed, result
        return "failed", failed, result

    async def _at_start(self) -> VerifyResult:
        if self.begin is None:
            self.begin, _ = await self._verify(await self._tree_of(self.queue.start))
        return self.begin

    async def _lost(self, result: VerifyResult) -> list[str]:
        """Checks that ran tests on the person's branch and run none any more. Another green
        check must not hide that."""
        if not result.empty:
            return []
        start = await self._at_start()
        return [x for x in result.empty if x in start.commands and x not in start.empty]

    async def _needs_changed_tests(self, tree: str, result: VerifyResult) -> tuple[str, ...]:
        """The edited tests or runner settings without which the merged code does not pass.

        Each run was tried with the original tests, but alone: a test that one run weakened,
        harmlessly for itself, may be the one that would catch the next."""
        async with base_copy(self.space) as path:
            place = replace(self.space, path=path, private=())
            changes = await tree_changes(place, tree)
            known = await tree_entries(place, self.queue.start)
            protect = self.project.protect
            edits = originals.find(changes, known, self.checks, (), result.plugins, protect=protect)
            if not edits.paths:
                return ()
            old = await mixed_tree(place, tree, edits.put_back)
        self.say("tests or their settings changed: running the ones of the branch as well …")
        again, _ = await self._verify(old)
        if again.proven and not await self._lost(again):
            return ()
        # a project without any test before has no originals: its first tests count (ADR 0015)
        first = (
            (again.skipped or again.nothing_ran)
            and result.tested
            and not edits.shadows
            and not any(path in known and scope.is_test(path) for path in edits.paths)
        )
        if first and (start := await self._at_start()) and (start.skipped or start.nothing_ran):
            return ()
        return edits.paths

    @staticmethod
    def _as_before(result: VerifyResult, before: VerifyResult) -> bool:
        """Whether every test that fails now failed for the same reason without the run."""
        return result.explained and all(
            any(failure.same_as(old) for old in before.failures) for failure in result.failures
        )

    async def _tree_of(self, commit: str) -> str:
        return await _text(self.queue.repo, "rev-parse", f"{commit}^{{tree}}")

    async def _verify(self, tree: str) -> tuple[VerifyResult, list[str]]:
        """What the checks say about ``tree``, and its files that are different afterwards."""
        limit = self.settings.verify.timeout_s
        async with base_copy(self.space, tree) as path:
            roots = (self.queue.repo, path)
            await asyncio.to_thread(project.bring, self.space, self.project.files, path)
            setup = project.checks(self.project.setup)
            failure = await set_up(path, setup, timeout_s=limit, forbidden_roots=roots)
            if failure is not None:
                return failure, []
            # what a run added counts as well, but cannot replace what was there before
            found = await project.find_checks(self.settings, path, self.queue.repo)
            commands = [*self.checks, *(check for check in found if check not in self.checks)]
            result = await verify(path, commands, timeout_s=limit, forbidden_roots=roots)
            place = replace(self.space, path=path, private=())
            wanted = await tree_entries(place, tree)
            now = await tree_entries(place, await workspace_tree(place))
            return result, [name for name, entry in wanted.items() if now.get(name) != entry]


async def land(store: StateStore, queue: Queue, *, accept_unproven: bool = False) -> str:
    """Move the person's branch to the checked commit, after they agreed to exactly this
    ``queue``. :attr:`Queue.doubts` need a separate agreement (``accept_unproven``). Returns
    the new commit's short hash."""
    try:
        await _move(store, queue, accept_unproven=accept_unproven)
    except Exception:
        stopped = store.cancel_requested(queue.merge_id)
        store.finish_run(queue.merge_id, "cancelled" if stopped else "failed")
        raise
    for step in queue.merged:
        sha = await _text(queue.repo, "rev-parse", "--short", str(step.commit))
        store.set_meta(step.run_id, "merged", f"{queue.into}@{sha}")
        store.set_meta(step.run_id, "merged.checks", step.outcome or "")
    store.set_meta(queue.merge_id, "landed", json.dumps([step.run_id for step in queue.merged]))
    store.finish_run(queue.merge_id, "done")
    return await _text(queue.repo, "rev-parse", "--short", queue.head)


def leave(store: StateStore, queue: Queue, *, declined: bool) -> None:
    """Nothing is merged: the person said no (``declined``), or only wanted to know."""
    store.finish_run(queue.merge_id, "cancelled" if declined else "done")


async def _move(store: StateStore, queue: Queue, *, accept_unproven: bool) -> None:
    if not queue.merged:
        raise OrchestraError("nothing to merge: every run was left out")
    if queue.doubts and not accept_unproven:
        raise OrchestraError(
            "the result is not proven, confirm that separately: " + "; ".join(queue.doubts)
        )
    await _refuse_moved(store, queue)
    _refuse_cancelled(store, queue)
    # On the command line, so no setting of the branch changes what this does. An ignored file
    # that the merge would replace stops it. The repository's own post-merge hook runs, as
    # after a merge by hand.
    options = ("--ff-only", "--no-squash", "--no-autostash", "--no-overwrite-ignore")
    moved = await git(queue.repo, "-c", "core.fsmonitor=false", "merge", *options, queue.head)
    # what counts is where the branch is: a hook may fail after the merge
    there = await git(queue.repo, "merge-base", "--is-ancestor", queue.head, "HEAD")
    on = await git(queue.repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    if not there.ok:
        detail = (moved.stderr_text or moved.stdout_text).strip()
        raise OrchestraError(f"nothing was merged: {detail}")
    if on.stdout_text.strip() != queue.into:
        raise OrchestraError(
            f"the project left {queue.into} during the merge: look at the branch it is on now, "
            f"{on.stdout_text.strip() or 'none'}, which was moved to {queue.head[:12]}"
        )


def _refuse_cancelled(store: StateStore, queue: Queue) -> None:
    if store.cancel_requested(queue.merge_id):
        raise OrchestraError(f"merge {queue.merge_id} was cancelled; nothing was merged")


async def _refuse_moved(store: StateStore, queue: Queue) -> None:
    for step in queue.merged:
        now = await branches.merge_target(store, step.run_id)
        if now.into != queue.into:
            raise OrchestraError(f"the project is on {now.into} now, not {queue.into}; start again")
        if now.head != step.target.head:
            raise OrchestraError(f"branch {now.branch.branch} moved since the checks; start again")
    if await _text(queue.repo, "rev-parse", "HEAD") != queue.start:
        raise OrchestraError(f"{queue.into} moved since the checks; start again")
    if await has_uncommitted_changes(queue.repo):
        raise OrchestraError(branches.DIRTY)


async def _merge_tree(repo: Path, ours: str, theirs: str) -> tuple[str | None, list[str]]:
    """The tree of a merge, or the files in conflict."""
    with no_hooks() as options:
        result = await git(
            repo, *options, "merge-tree", "--write-tree", "--name-only", "-z", ours, theirs
        )
    if result.returncode not in (0, 1) or result.truncated:
        raise OrchestraError(
            f"git merge-tree failed (it needs git 2.38 or later): {result.stderr_text.strip()}"
        )
    tree, *rest = result.stdout_text.split("\0")
    if result.returncode == 0:
        return tree.strip(), []
    names = rest[: rest.index("")] if "" in rest else rest  # then come messages for people
    return None, names


async def _commit_tree(repo: Path, tree: str, parents: Sequence[str], message: str) -> str:
    # as `git merge` would: people who sign their commits sign this one too
    asked = await git(repo, "config", "--type=bool", "--get", "commit.gpgsign")
    sign = ["-S"] if asked.stdout_text.strip() == "true" else []
    args = [part for parent in parents for part in ("-p", parent)]
    made = await git(repo, "commit-tree", *sign, *args, "-F", "-", tree, stdin=message.encode())
    if not made.ok:
        raise OrchestraError(f"git commit-tree failed: {made.stderr_text.strip()}")
    return made.stdout_text.strip()


async def _text(repo: Path, *args: str) -> str:
    result = await git(repo, *args)
    if not result.ok:
        raise OrchestraError(f"git {args[0]} failed: {result.stderr_text.strip()}")
    return result.stdout_text.strip()


def _names(names: Sequence[str]) -> str:
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return ", ".join(visible(name) for name in names[:5]) + more
