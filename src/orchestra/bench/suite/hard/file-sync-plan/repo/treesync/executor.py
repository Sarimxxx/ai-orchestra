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


def apply_plan(
    plan: SyncPlan,
    left: dict[str, FileEntry],
    right: dict[str, FileEntry],
    base: dict[str, FileEntry],
    *,
    dry_run: bool = False,
    skip_conflicts: bool = False,
) -> ApplyReport:
    """Apply ``plan`` to ``left``, ``right``, and ``base``."""
    # Update base with converged entries first.
    for path, entry in plan.converged_updates.items():
        base[path] = entry
    for path in plan.converged_deletes:
        base.pop(path, None)

    if plan.conflicts and not skip_conflicts:
        raise SyncConflictError(f"{len(plan.conflicts)} unresolved conflict(s)")

    if dry_run:
        return ApplyReport(
            applied=(),
            skipped_conflicts=plan.conflicts,
            dry_run=True,
        )

    applied: list[Action] = []
    for action in plan.actions:
        target = left if action.side == "left" else right
        source = right if action.side == "left" else left
        if isinstance(action, RenameAction):
            if action.old in target:
                entry = target.pop(action.old)
                target[action.new] = entry
                base.pop(action.old, None)
                base[action.new] = entry
                applied.append(action)
        elif isinstance(action, CopyAction):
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
