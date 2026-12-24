"""Migration runner with integrity verification, rollback safety, and dirty state."""

from __future__ import annotations

from collections.abc import Sequence

from migrun.checksum import canonical_checksum
from migrun.errors import (
    ChecksumMismatchError,
    DirtyStateError,
    IrreversibleMigrationError,
    MigrationError,
    MigrationExecutionError,
    MissingMigrationError,
    OutOfOrderError,
)
from migrun.models import Database, Migration, MigrationRecord
from migrun.state import HistoryStore


class MigrationRunner:
    """Applies and rolls back versioned migrations on a Database."""

    def __init__(self, db: Database, migrations: Sequence[Migration]) -> None:
        self._db = db
        self._history = HistoryStore(db)
        by_ver: dict[int, Migration] = {}
        for m in migrations:
            if isinstance(m.version, bool) or not isinstance(m.version, int) or m.version <= 0:
                raise MigrationError(f"migration version must be positive: {m.version}")
            if m.version in by_ver:
                raise MigrationError(f"duplicate migration version: {m.version}")
            by_ver[m.version] = m
        self._migrations = by_ver

    def status(self) -> list[MigrationRecord]:
        """Return all recorded migrations sorted by version."""
        return self._history.all()

    def pending(self) -> list[Migration]:
        """Return migrations not yet recorded in history, sorted by version."""
        seen = {r.version for r in self._history.all()}
        return [self._migrations[v] for v in sorted(self._migrations) if v not in seen]

    def verify(self) -> None:
        """Validate history for dirty records, missing scripts, and checksum drift."""
        for rec in self._history.all():
            if rec.status == "dirty":
                raise DirtyStateError(f"migration {rec.version} ({rec.name}) is dirty")
            mig = self._migrations.get(rec.version)
            if mig is None:
                raise MissingMigrationError(f"applied migration {rec.version} is missing")
            actual = canonical_checksum(mig.sql_up)
            if actual != rec.checksum:
                raise ChecksumMismatchError(
                    f"checksum mismatch for migration {rec.version} ({rec.name})"
                )

    def up(self, target: int | None = None, *, allow_out_of_order: bool = False) -> list[int]:
        self.verify()
        applied_vers = {r.version for r in self._history.all()}
        pending = [
            self._migrations[v]
            for v in sorted(self._migrations)
            if v not in applied_vers and (target is None or v <= target)
        ]
        max_applied = self._history.max_applied()
        if max_applied is not None and not allow_out_of_order:
            for m in pending:
                if m.version < max_applied:
                    raise OutOfOrderError(
                        f"migration {m.version} is older than max applied {max_applied}"
                    )

        done: list[int] = []
        for m in pending:
            chk = canonical_checksum(m.sql_up)
            snap = self._db.snapshot() if m.transactional else None
            try:
                m.up(self._db)
            except Exception as exc:
                if m.transactional and snap is not None:
                    self._db.restore(snap)
                else:
                    self._history.record(m.version, m.name, chk, "dirty")
                raise MigrationExecutionError(f"migration {m.version} up failed: {exc}") from exc
            self._history.record(m.version, m.name, chk, "applied")
            done.append(m.version)
        return done

    def down(self, target: int | None = None, *, steps: int | None = None) -> list[int]:
        self.verify()
        if target is not None and steps is not None:
            raise MigrationError("specify either target or steps, not both")
        applied = [r.version for r in reversed(self._history.all())]
        if steps is not None:
            if steps <= 0:
                raise MigrationError("steps must be positive")
            batch = applied[:steps]
        elif target is not None:
            batch = [v for v in applied if v > target]
        else:
            batch = applied

        # Pre-flight irreversibility check before executing any rollback.
        for v in batch:
            if self._migrations[v].down is None:
                raise IrreversibleMigrationError(f"migration {v} has no down function")

        done: list[int] = []
        for v in batch:
            m = self._migrations[v]
            snap = self._db.snapshot() if m.transactional else None
            try:
                assert m.down is not None
                m.down(self._db)
            except Exception as exc:
                if m.transactional and snap is not None:
                    self._db.restore(snap)
                else:
                    self._history.record(
                        m.version, m.name, canonical_checksum(m.sql_up), "dirty"
                    )
                raise MigrationExecutionError(f"migration {v} down failed: {exc}") from exc
            self._history.remove(v)
            done.append(v)
        return done

    def repair(self, version: int) -> None:
        rec = self._history.get(version)
        if rec is None or rec.status != "dirty":
            raise MigrationError(f"migration {version} is not dirty")
        self._history.remove(version)
