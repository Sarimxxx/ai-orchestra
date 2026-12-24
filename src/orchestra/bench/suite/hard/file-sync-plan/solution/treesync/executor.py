"""Executor for applying SyncPlan objects to in-memory trees."""

from __future__ import annotations

from treesync.errors import SyncConflictError
from treesync.models import (
    Action,
    ApplyReport,
    CopyAction,
    DeleteAction,
    FileEntry,
    RenameAction,
    SyncPlan,
)


def _conflict_paths(plan: SyncPlan) -> set[str]:
    paths: set[str] = set()
    for c in plan.conflicts:
        paths.update(c.paths)
    return paths


def _action_paths(action: Action) -> set[str]:
    if isinstance(action, RenameAction):
        return {action.old, action.new}
    if isinstance(action, CopyAction):
        return {action.src, action.dst}
    return {action.path}


def apply_plan(
    plan: SyncPlan,
    left: dict[str, FileEntry],
    right: dict[str, FileEntry],
    base: dict[str, FileEntry],
    *,
    dry_run: bool = False,
    skip_conflicts: bool = False,
) -> ApplyReport:
    """Apply ``plan`` to ``left``, ``right``, and ``base`` safely and atomically."""
    if dry_run:
        return ApplyReport(
            applied=(),
            skipped_conflicts=plan.conflicts,
            dry_run=True,
        )

    if plan.conflicts and not skip_conflicts:
        raise SyncConflictError(f"{len(plan.conflicts)} unresolved conflict(s)")

    blocked = _conflict_paths(plan) if skip_conflicts else set()

    for path, entry in plan.converged_updates.items():
        if path not in blocked:
            base[path] = entry
    for path in plan.converged_deletes:
        if path not in blocked:
            base.pop(path, None)

    applied: list[Action] = []

    # Stage all renames per side first so swaps and chains never clobber files.
    renames = [
        a for a in plan.actions
        if isinstance(a, RenameAction) and not (_action_paths(a) & blocked)
    ]
    for side in ("left", "right"):
        target = left if side == "left" else right
        side_renames = [a for a in renames if a.side == side and a.old in target]
        staged = [(a, target[a.old]) for a in side_renames]
        for a, _entry in staged:
            target.pop(a.old, None)
            base.pop(a.old, None)
        for a, entry in staged:
            target[a.new] = entry
            base[a.new] = entry
            applied.append(a)

    for action in plan.actions:
        if isinstance(action, RenameAction):
            continue
        if _action_paths(action) & blocked:
            continue
        target = left if action.side == "left" else right
        source = right if action.side == "left" else left
        if isinstance(action, CopyAction):
            if action.src in source:
                entry = source[action.src]
                target[action.dst] = entry
                base[action.dst] = entry
                applied.append(action)
        elif isinstance(action, DeleteAction):
            target.pop(action.path, None)
            base.pop(action.path, None)
            applied.append(action)

    return ApplyReport(
        applied=tuple(applied),
        skipped_conflicts=plan.conflicts,
        dry_run=False,
    )
