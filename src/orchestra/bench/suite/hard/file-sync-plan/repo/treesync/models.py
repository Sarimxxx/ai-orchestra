"""Models for tree entries, actions, conflicts, and plans."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass(frozen=True)
class FileEntry:
    """A single file snapshot in memory."""

    content: bytes
    mtime: int = 0

    @property
    def content_hash(self) -> str:
        """SHA-256 hex digest of ``content``."""
        return hashlib.sha256(self.content).hexdigest()


@dataclass(frozen=True)
class CopyAction:
    """Copy ``src`` from the opposite side to ``dst`` on ``side``."""

    side: str
    src: str
    dst: str


@dataclass(frozen=True)
class DeleteAction:
    """Delete ``path`` from ``side``."""

    side: str
    path: str


@dataclass(frozen=True)
class RenameAction:
    """Rename ``old`` to ``new`` on ``side``."""

    side: str
    old: str
    new: str


Action = CopyAction | DeleteAction | RenameAction


@dataclass(frozen=True)
class Conflict:
    """An unresolved synchronization conflict."""

    kind: str
    paths: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class SyncPlan:
    """Output of planning a three-way sync."""

    actions: tuple[Action, ...]
    conflicts: tuple[Conflict, ...]
    converged_updates: dict[str, FileEntry] = field(default_factory=dict)
    converged_deletes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ApplyReport:
    """Summary of applying a SyncPlan."""

    applied: tuple[Action, ...]
    skipped_conflicts: tuple[Conflict, ...]
    dry_run: bool
