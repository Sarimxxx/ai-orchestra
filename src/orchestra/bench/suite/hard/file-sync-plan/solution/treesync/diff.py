"""Content diffing and rename candidate helpers."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from treesync.models import FileEntry


@dataclass(frozen=True)
class SideChanges:
    """Changes observed on one side relative to ``base``."""

    created: dict[str, FileEntry]
    modified: dict[str, FileEntry]
    deleted: set[str]
    renames: dict[str, str]  # old_path -> new_path


def match_by_hash(
    deleted: Mapping[str, FileEntry],
    created: Mapping[str, FileEntry],
) -> dict[str, str]:
    """Greedily pair deleted and created paths sharing the same content hash.

    WARNING: This helper arbitrarily picks a match when multiple deletes or
    multiple creates share a hash, and MUST NOT be used for authoritative
    rename detection in sync planning.
    """
    by_hash: dict[str, list[str]] = {}
    for path in sorted(created):
        by_hash.setdefault(created[path].content_hash, []).append(path)
    pairs: dict[str, str] = {}
    for old_path in sorted(deleted):
        h = deleted[old_path].content_hash
        candidates = by_hash.get(h)
        if candidates:
            pairs[old_path] = candidates.pop(0)
    return pairs


def detect_unique_renames(
    deleted: Mapping[str, FileEntry],
    created: Mapping[str, FileEntry],
) -> dict[str, str]:
    """Pair deleted and created paths only when their content hash is unique on both sides."""
    del_by_hash: dict[str, list[str]] = {}
    for path, entry in sorted(deleted.items()):
        del_by_hash.setdefault(entry.content_hash, []).append(path)
    cre_by_hash: dict[str, list[str]] = {}
    for path, entry in sorted(created.items()):
        cre_by_hash.setdefault(entry.content_hash, []).append(path)

    pairs: dict[str, str] = {}
    for h, del_paths in del_by_hash.items():
        cre_paths = cre_by_hash.get(h, [])
        if len(del_paths) == 1 and len(cre_paths) == 1:
            pairs[del_paths[0]] = cre_paths[0]
    return pairs


def compute_side_changes(
    side: Mapping[str, FileEntry],
    base: Mapping[str, FileEntry],
) -> SideChanges:
    """Classify creates, modifies, deletes, and strictly 1-to-1 renames for one side."""
    created: dict[str, FileEntry] = {}
    modified: dict[str, FileEntry] = {}
    deleted: set[str] = set()

    for path, entry in side.items():
        if path not in base:
            created[path] = entry
        elif entry.content_hash != base[path].content_hash:
            modified[path] = entry

    for path in base:
        if path not in side:
            deleted.add(path)

    deleted_entries = {p: base[p] for p in deleted}
    renames = detect_unique_renames(deleted_entries, created)
    for old_path, new_path in renames.items():
        deleted.discard(old_path)
        created.pop(new_path, None)

    return SideChanges(
        created=created,
        modified=modified,
        deleted=deleted,
        renames=renames,
    )
