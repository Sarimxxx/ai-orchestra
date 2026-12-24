"""Three-way sync planner."""

from __future__ import annotations

from collections.abc import Mapping

from treesync.diff import compute_side_changes
from treesync.models import (
    Action,
    Conflict,
    CopyAction,
    DeleteAction,
    FileEntry,
    RenameAction,
    SyncPlan,
)


def _newer(a: FileEntry, b: FileEntry) -> FileEntry:
    return a if a.mtime >= b.mtime else b


def _action_key(action: Action) -> tuple[str, str, str]:
    if isinstance(action, CopyAction):
        return ("CopyAction", action.side, action.dst)
    if isinstance(action, DeleteAction):
        return ("DeleteAction", action.side, action.path)
    return ("RenameAction", action.side, action.old)


def build_plan(
    left: Mapping[str, FileEntry],
    right: Mapping[str, FileEntry],
    base: Mapping[str, FileEntry],
) -> SyncPlan:
    """Compare ``left`` and ``right`` against ``base`` and build a SyncPlan."""
    l_ch = compute_side_changes(left, base)
    r_ch = compute_side_changes(right, base)

    actions: list[Action] = []
    conflicts: list[Conflict] = []
    converged_updates: dict[str, FileEntry] = {}
    converged_deletes: list[str] = []

    handled_left_ren: set[str] = set()
    handled_right_ren: set[str] = set()
    consumed_left_cre: set[str] = set()
    consumed_right_cre: set[str] = set()

    # Handle renames on left
    for old_p, new_p in l_ch.renames.items():
        if old_p in r_ch.renames:
            r_new = r_ch.renames[old_p]
            handled_left_ren.add(old_p)
            handled_right_ren.add(old_p)
            if r_new == new_p:
                converged_updates[new_p] = _newer(left[new_p], right[r_new])
                converged_deletes.append(old_p)
            else:
                conflicts.append(
                    Conflict(
                        "rename_rename",
                        tuple(sorted((old_p, new_p, r_new))),
                        f"both sides renamed {old_p} to different targets",
                    )
                )
        elif old_p in r_ch.modified:
            handled_left_ren.add(old_p)
            conflicts.append(
                Conflict(
                    "rename_modify",
                    tuple(sorted((old_p, new_p))),
                    f"left renamed {old_p} while right modified it",
                )
            )
        elif old_p in r_ch.deleted:
            handled_left_ren.add(old_p)
            conflicts.append(
                Conflict(
                    "rename_delete",
                    tuple(sorted((old_p, new_p))),
                    f"left renamed {old_p} while right deleted it",
                )
            )
        elif new_p in r_ch.created and right[new_p].content_hash != left[new_p].content_hash:
            handled_left_ren.add(old_p)
            consumed_right_cre.add(new_p)
            conflicts.append(
                Conflict(
                    "rename_collision",
                    tuple(sorted((old_p, new_p))),
                    f"left renamed {old_p} to {new_p} colliding with right create",
                )
            )
        else:
            handled_left_ren.add(old_p)
            actions.append(RenameAction("right", old_p, new_p))

    # Handle remaining renames on right
    for old_p, new_p in r_ch.renames.items():
        if old_p in handled_right_ren:
            continue
        if old_p in l_ch.modified:
            handled_right_ren.add(old_p)
            conflicts.append(
                Conflict(
                    "rename_modify",
                    tuple(sorted((old_p, new_p))),
                    f"right renamed {old_p} while left modified it",
                )
            )
        elif old_p in l_ch.deleted:
            handled_right_ren.add(old_p)
            conflicts.append(
                Conflict(
                    "rename_delete",
                    tuple(sorted((old_p, new_p))),
                    f"right renamed {old_p} while left deleted it",
                )
            )
        elif new_p in l_ch.created and left[new_p].content_hash != right[new_p].content_hash:
            handled_right_ren.add(old_p)
            consumed_left_cre.add(new_p)
            conflicts.append(
                Conflict(
                    "rename_collision",
                    tuple(sorted((old_p, new_p))),
                    f"right renamed {old_p} to {new_p} colliding with left create",
                )
            )
        else:
            handled_right_ren.add(old_p)
            actions.append(RenameAction("left", old_p, new_p))

    # Modifications and deletes
    all_mod_del = sorted(
        set(l_ch.modified) | set(r_ch.modified) | l_ch.deleted | r_ch.deleted
    )
    for p in all_mod_del:
        if p in handled_left_ren or p in handled_right_ren:
            continue
        lm, rm = p in l_ch.modified, p in r_ch.modified
        ld, rd = p in l_ch.deleted, p in r_ch.deleted
        if lm and rm:
            if left[p].content_hash == right[p].content_hash:
                converged_updates[p] = _newer(left[p], right[p])
            else:
                conflicts.append(Conflict("modify_modify", (p,), f"both sides modified {p}"))
        elif ld and rd:
            converged_deletes.append(p)
        elif lm and rd:
            conflicts.append(Conflict("modify_delete", (p,), f"left modified {p}, right deleted"))
        elif rm and ld:
            conflicts.append(Conflict("modify_delete", (p,), f"right modified {p}, left deleted"))
        elif lm:
            actions.append(CopyAction("right", p, p))
        elif rm:
            actions.append(CopyAction("left", p, p))
        elif ld:
            actions.append(DeleteAction("right", p))
        elif rd:
            actions.append(DeleteAction("left", p))

    # Creates
    all_created = sorted(set(l_ch.created) | set(r_ch.created))
    for p in all_created:
        lc = p in l_ch.created and p not in consumed_left_cre
        rc = p in r_ch.created and p not in consumed_right_cre
        if lc and rc:
            if left[p].content_hash == right[p].content_hash:
                converged_updates[p] = _newer(left[p], right[p])
            else:
                conflicts.append(Conflict("create_create", (p,), f"both sides created {p}"))
        elif lc:
            actions.append(CopyAction("right", p, p))
        elif rc:
            actions.append(CopyAction("left", p, p))

    actions.sort(key=_action_key)
    conflicts.sort(key=lambda c: (c.kind, c.paths))
    return SyncPlan(
        actions=tuple(actions),
        conflicts=tuple(conflicts),
        converged_updates=converged_updates,
        converged_deletes=tuple(sorted(set(converged_deletes))),
    )
