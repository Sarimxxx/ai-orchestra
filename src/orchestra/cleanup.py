"""``orchestra clean``: remove what finished runs left behind (audit C6).

Every writing run keeps its worktree and branch so the person can inspect, resume or
merge it. Over time they pile up. This module finds the leftovers of runs that finished
long enough ago and removes them, conservatively:

* only worktrees inside ai-orchestra's own ``<state>/worktrees`` folder, never a path
  elsewhere, whatever the database says;
* only branches named ``orchestra/…``; a successful run's branch holds the result the
  person may still merge, so it goes only when asked (``branches=True``);
* running runs are never touched; nothing happens without ``apply``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from orchestra.core.state import StateStore
from orchestra.workspace import git

BRANCH_PREFIX = "orchestra/"


@dataclass(frozen=True)
class Leftover:
    run_id: int
    status: str
    finished_at: datetime
    repo: Path
    worktree: Path | None
    branch: str | None


@dataclass
class CleanReport:
    leftovers: list[Leftover] = field(default_factory=list)
    #: Finished runs old enough whose progress lines (``run_events``) may go.
    event_runs: list[int] = field(default_factory=list)
    removed_worktrees: int = 0
    deleted_branches: int = 0
    pruned_events: int = 0
    errors: list[str] = field(default_factory=list)


def _inside(path: Path, root: Path) -> bool:
    try:
        resolved, base = path.resolve(), root.resolve()
    except OSError:
        return False
    return os.path.normcase(str(resolved)).startswith(os.path.normcase(str(base)) + os.sep)


def find(
    store: StateStore,
    worktree_root: Path,
    *,
    older_than: timedelta,
    branches: bool = False,
    now: datetime | None = None,
) -> CleanReport:
    """What a clean would remove; changes nothing."""
    cutoff = (now or datetime.now(UTC)) - older_than
    report = CleanReport()
    for run in store.list_runs(limit=1_000_000):
        if run.status == "running" or run.finished_at is None or run.finished_at > cutoff:
            continue
        report.event_runs.append(run.id)
        if not run.mode.startswith("run:"):
            continue
        meta = store.meta(run.id)
        if not meta.get("repo"):
            continue
        worktree = Path(meta["worktree"]) if meta.get("worktree") else None
        if worktree is not None and not (worktree.exists() and _inside(worktree, worktree_root)):
            worktree = None  # gone already, or not ours to delete
        branch = meta.get("branch") or None
        if branch is not None and (
            not branch.startswith(BRANCH_PREFIX) or (run.status == "done" and not branches)
        ):
            branch = None
        if worktree is not None or branch is not None:
            report.leftovers.append(
                Leftover(run.id, run.status, run.finished_at, Path(meta["repo"]), worktree, branch)
            )
    return report


async def apply(store: StateStore, report: CleanReport) -> CleanReport:
    """Remove what :func:`find` listed; errors are collected, not raised."""
    repos: set[Path] = set()
    for item in report.leftovers:
        repos.add(item.repo)
        if item.worktree is not None:
            result = await git(item.repo, "worktree", "remove", "--force", str(item.worktree))
            if result.ok:
                report.removed_worktrees += 1
            else:
                report.errors.append(f"run {item.run_id}: {result.stderr_text.strip()[:200]}")
                continue  # its branch is still checked out there
        if item.branch is not None:
            known = await git(
                item.repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{item.branch}"
            )
            if not known.ok:
                continue
            result = await git(item.repo, "branch", "-D", item.branch)
            if result.ok:
                report.deleted_branches += 1
            else:
                report.errors.append(f"run {item.run_id}: {result.stderr_text.strip()[:200]}")
    for repo in sorted(repos):
        await git(repo, "worktree", "prune")
    report.pruned_events = store.prune_events(report.event_runs)
    return report
