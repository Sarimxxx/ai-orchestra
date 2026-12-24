"""Migration history store inside Database."""

from __future__ import annotations

from migrun.models import Database, MigrationRecord

HISTORY_KEY = "__schema_migrations__"


class HistoryStore:
    """Reads and writes migration records inside ``db.data``."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def _raw(self) -> dict[int, MigrationRecord]:
        raw = self._db.data.get(HISTORY_KEY)
        if not isinstance(raw, dict):
            return {}
        return dict(raw)

    def all(self) -> list[MigrationRecord]:
        records = self._raw()
        return [records[v] for v in sorted(records)]

    def get(self, version: int) -> MigrationRecord | None:
        return self._raw().get(version)

    def has_dirty(self) -> bool:
        return any(r.status == "dirty" for r in self._raw().values())

    def max_applied(self) -> int | None:
        applied = [r.version for r in self._raw().values() if r.status == "applied"]
        return max(applied) if applied else None

    def record(self, version: int, name: str, checksum: str, status: str = "applied") -> None:
        records = self._raw()
        records[version] = MigrationRecord(version, name, checksum, status)
        self._db.data[HISTORY_KEY] = records

    def remove(self, version: int) -> None:
        records = self._raw()
        records.pop(version, None)
        self._db.data[HISTORY_KEY] = records

    def applied_versions(self) -> list[int]:
        """Return sorted versions whose status is ``applied``."""
        return [r.version for r in self.all() if r.status == "applied"]

    def dirty_versions(self) -> list[int]:
        """Return sorted versions whose status is ``dirty``."""
        return [r.version for r in self.all() if r.status == "dirty"]

    def is_applied(self, version: int) -> bool:
        """Return True if ``version`` is recorded with status ``applied``."""
        rec = self.get(version)
        return rec is not None and rec.status == "applied"

    def count(self) -> int:
        """Return total number of recorded migration entries."""
        return len(self._raw())
