"""Models for database state, migrations, and history records."""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class Database:
    """Minimal in-memory database supporting snapshots for transactional rollback."""

    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    def snapshot(self) -> dict[str, Any]:
        """Return a deep copy of the entire database state."""
        return copy.deepcopy(self.data)

    def restore(self, snap: dict[str, Any]) -> None:
        """Replace database state with a deep copy of ``snap``."""
        self.data.clear()
        self.data.update(copy.deepcopy(snap))

    def has_key(self, key: str) -> bool:
        """Return True if ``key`` exists in database storage."""
        return key in self.data

    def get(self, key: str, default: Any = None) -> Any:
        """Fetch a value from database storage."""
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """Store a value under ``key`` in database storage."""
        self.data[key] = value

    def delete(self, key: str) -> None:
        """Delete ``key`` from database storage if present."""
        self.data.pop(key, None)

    def keys(self) -> list[str]:
        """Return sorted user and internal keys stored in the database."""
        return sorted(self.data)


@dataclass(frozen=True)
class Migration:
    """A single versioned schema or data migration."""

    version: int
    name: str
    up: Callable[[Database], None]
    down: Callable[[Database], None] | None = None
    sql_up: str = ""
    sql_down: str = ""
    transactional: bool = True

    @property
    def is_reversible(self) -> bool:
        """Return True when this migration provides a rollback callable."""
        return self.down is not None


@dataclass(frozen=True)
class MigrationRecord:
    """A persisted entry in migration history."""

    version: int
    name: str
    checksum: str
    status: str = "applied"

    @property
    def is_dirty(self) -> bool:
        """Return True when this record represents a failed non-transactional run."""
        return self.status == "dirty"

    @property
    def is_applied(self) -> bool:
        """Return True when this record represents a completed migration."""
        return self.status == "applied"
