"""Persistent state in SQLite (WAL): runs, attempts and quota snapshots.

The schema is versioned with ``PRAGMA user_version``; migrations run in order inside a
transaction when the store is opened.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Final

from orchestra.core import owner
from orchestra.core.models import AttemptRecord, ProviderName, QuotaSnapshot, QuotaWindow

_MIGRATIONS: Final[tuple[str, ...]] = (
    """
    CREATE TABLE runs (
        id          INTEGER PRIMARY KEY,
        mode        TEXT    NOT NULL,
        status      TEXT    NOT NULL DEFAULT 'running',
        created_at  REAL    NOT NULL,
        finished_at REAL
    );
    CREATE TABLE attempts (
        id          INTEGER PRIMARY KEY,
        run_id      INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        provider    TEXT    NOT NULL,
        model       TEXT,
        effort      TEXT,
        role        TEXT    NOT NULL,
        outcome     TEXT    NOT NULL,
        duration_s  REAL    NOT NULL,
        error       TEXT,
        started_at  REAL    NOT NULL
    );
    CREATE INDEX attempts_run ON attempts(run_id);
    CREATE TABLE quota_windows (
        id            INTEGER PRIMARY KEY,
        provider      TEXT NOT NULL,
        pool          TEXT NOT NULL,
        kind          TEXT NOT NULL,
        used_fraction REAL,
        resets_at     REAL,
        observed_at   REAL NOT NULL,
        source        TEXT NOT NULL
    );
    CREATE INDEX quota_latest ON quota_windows(provider, pool, observed_at);
    """,
    """
    CREATE TABLE cost_samples (
        id          INTEGER PRIMARY KEY,
        provider    TEXT NOT NULL,
        model       TEXT NOT NULL,
        effort      TEXT NOT NULL,
        pool        TEXT NOT NULL,
        delta       REAL NOT NULL,
        observed_at REAL NOT NULL
    );
    CREATE INDEX cost_by_model ON cost_samples(provider, model, effort, id);
    """,
    """
    CREATE TABLE run_meta (
        run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        key    TEXT    NOT NULL,
        value  TEXT    NOT NULL,
        PRIMARY KEY (run_id, key)
    );
    CREATE TABLE run_steps (
        run_id      INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        idx         INTEGER NOT NULL,
        kind        TEXT    NOT NULL,
        status      TEXT    NOT NULL,
        detail      TEXT    NOT NULL DEFAULT '',
        updated_at  REAL    NOT NULL,
        PRIMARY KEY (run_id, idx)
    );
    """,
    """
    CREATE TABLE run_events (
        id      INTEGER PRIMARY KEY,
        run_id  INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        at      REAL    NOT NULL,
        line    TEXT    NOT NULL
    );
    CREATE INDEX run_events_run ON run_events(run_id, id);
    """,
    """
    ALTER TABLE quota_windows ADD COLUMN paid TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE cost_samples ADD COLUMN kind TEXT NOT NULL DEFAULT 'ask';
    ALTER TABLE attempts ADD COLUMN requested_model TEXT;
    """,
)

#: Runs this process started or resumed: Ctrl+C closes them even where a process start
#: time cannot be read (no owner token, e.g. macOS; audit R11).
_RUNS_HERE: set[tuple[str, int]] = set()


#: Longest progress line kept in ``run_events``.
EVENT_MAX_CHARS: Final = 500
#: ``run_meta`` keys of run control (``orchestra logs`` / ``orchestra cancel``).
OWNER_PID: Final = "owner.pid"
OWNER_STARTED: Final = "owner.started"
#: "1" when the owner is a long-lived host (window, MCP server): never killed by cancel.
OWNER_HOST: Final = "owner.host"
CANCEL_KEY: Final = "cancel.requested"
PARENT_KEY: Final = "parent"

SCHEMA_VERSION: Final = len(_MIGRATIONS)


def _ts(value: datetime | None) -> float | None:
    return None if value is None else value.timestamp()


def _dt(value: float | None) -> datetime | None:
    return None if value is None else datetime.fromtimestamp(value, UTC)


def _like_prefix(prefix: str) -> str:
    """A LIKE pattern matching ``prefix`` literally (``_`` and ``%`` escaped)."""
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"


@dataclass(frozen=True, slots=True)
class RunSummary:
    """One row of ``orchestra history``: a run with its attempts rolled up."""

    id: int
    mode: str
    status: str
    created_at: datetime
    finished_at: datetime | None
    calls: int
    agent_seconds: float
    providers: tuple[str, ...]
    branch: str | None
    #: What backs the result (ADR 0015); ``None`` = not a finished writing run, or older.
    proof: str | None = None


_RUN_SUMMARY_SQL = """
    SELECT r.id, r.mode, r.status, r.created_at, r.finished_at,
           COUNT(a.id) AS calls,
           COALESCE(SUM(a.duration_s), 0.0) AS agent_seconds,
           GROUP_CONCAT(DISTINCT a.provider) AS providers,
           (SELECT value FROM run_meta m WHERE m.run_id = r.id AND m.key = 'branch') AS branch,
           (SELECT value FROM run_meta m WHERE m.run_id = r.id AND m.key = 'proof') AS proof
    FROM runs r LEFT JOIN attempts a ON a.run_id = r.id
"""


@dataclass(frozen=True, slots=True)
class RunEvent:
    """One progress line of a run (``orchestra logs``)."""

    id: int
    run_id: int
    at: datetime
    line: str


def _summary(row: sqlite3.Row) -> RunSummary:
    providers = str(row["providers"]).split(",") if row["providers"] else []
    return RunSummary(
        id=int(row["id"]),
        mode=str(row["mode"]),
        status=str(row["status"]),
        created_at=datetime.fromtimestamp(row["created_at"], UTC),
        finished_at=_dt(row["finished_at"]),
        calls=int(row["calls"]),
        agent_seconds=float(row["agent_seconds"]),
        providers=tuple(sorted(providers)),
        branch=None if row["branch"] is None else str(row["branch"]),
        proof=str(row["proof"]) if row["proof"] else None,
    )


class StateStore:
    """Thin, explicit wrapper around one SQLite connection."""

    def __init__(self, path: Path, *, measure_cost: bool = True) -> None:
        self.measure_cost = measure_cost
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._db = sqlite3.connect(path, isolation_level=None, timeout=5.0)
        try:
            self._db.row_factory = sqlite3.Row
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA foreign_keys=ON")
            self._migrate()
        except BaseException:
            self._db.close()
            raise

    def __enter__(self) -> StateStore:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._db.close()

    @property
    def schema_version(self) -> int:
        row = self._db.execute("PRAGMA user_version").fetchone()
        return int(row[0])

    def _check_version(self, current: int) -> None:
        if current > SCHEMA_VERSION:
            raise RuntimeError(
                f"state database {self.path} has schema v{current}; this ai-orchestra "
                f"understands up to v{SCHEMA_VERSION}. Upgrade ai-orchestra."
            )

    def _migrate(self) -> None:
        """Bring the schema up to date. The version is read again under the write lock:
        two processes opening an old database at once must not both migrate it."""
        self._check_version(self.schema_version)
        if self.schema_version == SCHEMA_VERSION:
            return
        self._db.execute("BEGIN IMMEDIATE")
        try:
            current = self.schema_version
            self._check_version(current)
            for version, script in enumerate(_MIGRATIONS[current:], start=current + 1):
                for statement in (part.strip() for part in script.split(";")):
                    if statement:
                        self._db.execute(statement)
                self._db.execute(f"PRAGMA user_version = {version}")
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    # ----------------------------------------------------------------- runs
    def start_run(self, mode: str) -> int:
        """A new run, owned by this process (``orchestra cancel`` needs to know which)."""
        pid, token = owner.me()
        with self._transaction():
            cursor = self._db.execute(
                "INSERT INTO runs (mode, created_at) VALUES (?, ?)",
                (mode, datetime.now(UTC).timestamp()),
            )
            if cursor.lastrowid is None:  # pragma: no cover - sqlite always sets it
                raise RuntimeError("sqlite did not return a row id")
            run_id = cursor.lastrowid
            _RUNS_HERE.add((self._key, run_id))
            self.set_meta(run_id, OWNER_PID, str(pid))
            if token is not None:
                self.set_meta(run_id, OWNER_STARTED, token)
            if owner.is_host():
                self.set_meta(run_id, OWNER_HOST, "1")
        return run_id

    def finish_run(self, run_id: int, status: str) -> None:
        cursor = self._db.execute(
            "UPDATE runs SET status = ?, finished_at = ? WHERE id = ?",
            (status, datetime.now(UTC).timestamp(), run_id),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"no run with id {run_id}")

    def run_status(self, run_id: int) -> str:
        row = self._db.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"no run with id {run_id}")
        return str(row["status"])

    def list_runs(
        self, *, limit: int = 20, mode_prefix: str | None = None, exclude_prefix: str | None = None
    ) -> list[RunSummary]:
        """The newest ``limit`` runs, newest first, optionally filtered by mode prefix."""
        where: list[str] = []
        params: list[object] = []
        if mode_prefix:
            where.append("r.mode LIKE ? ESCAPE '\\'")
            params.append(_like_prefix(mode_prefix))
        if exclude_prefix:
            where.append("r.mode NOT LIKE ? ESCAPE '\\'")
            params.append(_like_prefix(exclude_prefix))
        sql = _RUN_SUMMARY_SQL
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " GROUP BY r.id ORDER BY r.id DESC LIMIT ?"
        params.append(limit)
        return [_summary(row) for row in self._db.execute(sql, params).fetchall()]

    def get_run(self, run_id: int) -> RunSummary:
        row = self._db.execute(
            _RUN_SUMMARY_SQL + " WHERE r.id = ? GROUP BY r.id", (run_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"no run with id {run_id}")
        return _summary(row)

    # ------------------------------------------------------------- attempts
    def record_attempt(self, attempt: AttemptRecord, *, requested_model: str | None = None) -> int:
        cursor = self._db.execute(
            """INSERT INTO attempts
               (run_id, provider, model, effort, role, outcome, duration_s, error, started_at,
                requested_model)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                attempt.run_id,
                attempt.provider,
                attempt.model,
                attempt.effort,
                attempt.role,
                attempt.outcome,
                attempt.duration_s,
                attempt.error,
                attempt.started_at.timestamp(),
                requested_model,
            ),
        )
        if cursor.lastrowid is None:  # pragma: no cover
            raise RuntimeError("sqlite did not return a row id")
        return cursor.lastrowid

    def attempts(self, run_id: int, *, requested: bool = False) -> list[AttemptRecord]:
        rows = self._db.execute(
            "SELECT * FROM attempts WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
        return [
            AttemptRecord(
                run_id=row["run_id"],
                provider=row["provider"],
                model=(row["requested_model"] or row["model"]) if requested else row["model"],
                effort=row["effort"],
                role=row["role"],
                outcome=row["outcome"],
                duration_s=row["duration_s"],
                error=row["error"],
                started_at=datetime.fromtimestamp(row["started_at"], UTC),
            )
            for row in rows
        ]

    # ---------------------------------------------------------------- quota
    def record_quota(self, snapshot: QuotaSnapshot) -> None:
        observed = snapshot.observed_at.timestamp()
        with self._transaction():
            if self._db.execute(
                "SELECT 1 FROM quota_windows WHERE provider=? AND pool=? AND observed_at=?",
                (snapshot.provider, snapshot.pool, observed),
            ).fetchone():
                return
            self._db.executemany(
                """INSERT INTO quota_windows
                   (provider, pool, kind, used_fraction, resets_at, observed_at, source, paid)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        snapshot.provider,
                        snapshot.pool,
                        window.kind,
                        window.used_fraction,
                        _ts(window.resets_at),
                        observed,
                        snapshot.source,
                        json.dumps(snapshot.paid),
                    )
                    for window in snapshot.windows
                ],
            )

    def latest_quota(self, provider: ProviderName) -> list[QuotaSnapshot]:
        """The most recent snapshot of every pool of ``provider``."""
        rows = self._db.execute(
            """SELECT q.* FROM quota_windows q
               JOIN (SELECT pool, MAX(observed_at) AS latest FROM quota_windows
                     WHERE provider = ? GROUP BY pool) newest
                 ON q.pool = newest.pool AND q.observed_at = newest.latest
               WHERE q.provider = ?
               ORDER BY q.pool, q.id""",
            (provider, provider),
        ).fetchall()
        grouped: dict[str, list[sqlite3.Row]] = {}
        for row in rows:
            grouped.setdefault(row["pool"], []).append(row)
        return [
            QuotaSnapshot(
                provider=provider,
                pool=pool,
                windows=tuple(
                    QuotaWindow(
                        kind=row["kind"],
                        used_fraction=row["used_fraction"],
                        resets_at=_dt(row["resets_at"]),
                    )
                    for row in pool_rows
                ),
                observed_at=datetime.fromtimestamp(pool_rows[0]["observed_at"], UTC),
                source=pool_rows[0]["source"],
                paid=tuple(json.loads(pool_rows[0]["paid"])),
            )
            for pool, pool_rows in grouped.items()
        ]

    # ------------------------------------------------------- run checkpoints
    def set_meta(self, run_id: int, key: str, value: str) -> None:
        self._db.execute(
            "INSERT INTO run_meta (run_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT(run_id, key) DO UPDATE SET value = excluded.value",
            (run_id, key, value),
        )

    def meta(self, run_id: int) -> dict[str, str]:
        rows = self._db.execute(
            "SELECT key, value FROM run_meta WHERE run_id = ?", (run_id,)
        ).fetchall()
        return {str(row["key"]): str(row["value"]) for row in rows}

    def set_step(self, run_id: int, idx: int, kind: str, status: str, detail: str = "") -> None:
        self._db.execute(
            "INSERT INTO run_steps (run_id, idx, kind, status, detail, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(run_id, idx) DO UPDATE SET "
            "kind = excluded.kind, status = excluded.status, detail = excluded.detail, "
            "updated_at = excluded.updated_at",
            (run_id, idx, kind, status, detail, datetime.now(UTC).timestamp()),
        )

    def steps(self, run_id: int) -> list[tuple[int, str, str, str]]:
        rows = self._db.execute(
            "SELECT idx, kind, status, detail FROM run_steps WHERE run_id = ? ORDER BY idx",
            (run_id,),
        ).fetchall()
        return [(int(r["idx"]), str(r["kind"]), str(r["status"]), str(r["detail"])) for r in rows]

    def set_run_status(self, run_id: int, status: str) -> None:
        self._db.execute("UPDATE runs SET status = ? WHERE id = ?", (status, run_id))

    # ------------------------------------------------------- run control
    def add_event(self, run_id: int, line: str) -> None:
        """One progress line for ``orchestra logs`` (cut at ``EVENT_MAX_CHARS``)."""
        self._db.execute(
            "INSERT INTO run_events (run_id, at, line) VALUES (?, ?, ?)",
            (run_id, datetime.now(UTC).timestamp(), line[:EVENT_MAX_CHARS]),
        )

    def events(
        self, run_ids: Sequence[int], *, after: int = 0, limit: int | None = None
    ) -> list[RunEvent]:
        """Progress lines of these runs with an id above ``after``, oldest first; at most
        ``limit`` of them when given."""
        if not run_ids:
            return []
        marks = ", ".join("?" * len(run_ids))
        rows = self._db.execute(
            f"SELECT id, run_id, at, line FROM run_events "  # noqa: S608 - only "?" marks
            f"WHERE run_id IN ({marks}) AND id > ? ORDER BY id LIMIT ?",
            (*run_ids, after, -1 if limit is None else limit),
        ).fetchall()
        return [
            RunEvent(
                int(r["id"]),
                int(r["run_id"]),
                datetime.fromtimestamp(r["at"], UTC),
                str(r["line"]),
            )
            for r in rows
        ]

    def prune_events(self, run_ids: Sequence[int]) -> int:
        """Drop the progress lines of these runs (``orchestra clean``); returns the count."""
        removed = 0
        for start in range(0, len(run_ids), 500):
            chunk = list(run_ids[start : start + 500])
            marks = ", ".join("?" * len(chunk))
            cursor = self._db.execute(
                f"DELETE FROM run_events WHERE run_id IN ({marks})",  # noqa: S608 - only "?"
                chunk,
            )
            removed += cursor.rowcount
        return removed

    def running_owned_by(self, pid: int, token: str) -> list[int]:
        """Runs still marked running whose owner is this exact process."""
        rows = self._db.execute(
            "SELECT r.id FROM runs r "
            "JOIN run_meta p ON p.run_id = r.id AND p.key = ? AND p.value = ? "
            "JOIN run_meta t ON t.run_id = r.id AND t.key = ? AND t.value = ? "
            "WHERE r.status = 'running' ORDER BY r.id",
            (OWNER_PID, str(pid), OWNER_STARTED, token),
        ).fetchall()
        return [int(r["id"]) for r in rows]

    def children(self, run_id: int) -> list[int]:
        """Runs started for this one (the racers of a race, the rungs of a ladder)."""
        rows = self._db.execute(
            "SELECT run_id FROM run_meta WHERE key = ? AND value = ? ORDER BY run_id",
            (PARENT_KEY, str(run_id)),
        ).fetchall()
        return [int(r["run_id"]) for r in rows]

    def claim(self, run_id: int) -> tuple[int, str | None] | None:
        """Take over a stopped run for ``--resume``: this process becomes its owner, the
        run is ``running`` again and an old cancel request is dropped.

        Returns ``None`` when done; while the run's owner still works on it, nothing is
        changed and that owner ``(pid, token)`` is returned. Raises ``KeyError``."""
        pid, token = owner.me()
        with self._transaction():
            status = self.run_status(run_id)
            meta = self.meta(run_id)
            held = meta.get(OWNER_PID, "")
            held_pid = int(held) if held.isdigit() else None
            held_token = meta.get(OWNER_STARTED)
            if (
                status == "running"
                and held_pid is not None
                and held_pid != pid
                and owner.alive(held_pid, held_token)
            ):
                return held_pid, held_token
            self._db.execute(
                "UPDATE runs SET status = 'running', finished_at = NULL WHERE id = ?", (run_id,)
            )
            _RUNS_HERE.add((self._key, run_id))
            self.set_meta(run_id, OWNER_PID, str(pid))
            if token is not None:
                self.set_meta(run_id, OWNER_STARTED, token)
            else:
                self._db.execute(
                    "DELETE FROM run_meta WHERE run_id = ? AND key = ?", (run_id, OWNER_STARTED)
                )
            if owner.is_host():
                self.set_meta(run_id, OWNER_HOST, "1")
            else:
                self._db.execute(
                    "DELETE FROM run_meta WHERE run_id = ? AND key = ?", (run_id, OWNER_HOST)
                )
            self.clear_cancel(run_id)
        return None

    @property
    def _key(self) -> str:
        return str(self.path.resolve())

    def running_here(self) -> list[int]:
        """Runs of this database that this process started or resumed, still running."""
        here = sorted(run_id for key, run_id in _RUNS_HERE if key == self._key)
        if not here:
            return []
        marks = ", ".join("?" * len(here))
        rows = self._db.execute(
            f"SELECT id FROM runs WHERE status = 'running' AND id IN ({marks})",  # noqa: S608
            here,
        ).fetchall()
        return [int(r["id"]) for r in rows]

    def request_cancel(self, run_id: int) -> None:
        self.set_meta(run_id, CANCEL_KEY, str(datetime.now(UTC).timestamp()))

    def clear_cancel(self, run_id: int) -> None:
        self._db.execute("DELETE FROM run_meta WHERE run_id = ? AND key = ?", (run_id, CANCEL_KEY))

    def cancel_requested(self, run_id: int) -> bool:
        """Whether ``orchestra cancel`` asked to stop this run or the run it belongs to."""
        row = self._db.execute(
            "SELECT 1 FROM run_meta WHERE key = ? AND (run_id = ? OR run_id = ("
            "SELECT p.id FROM run_meta m JOIN runs p ON p.id = CAST(m.value AS INTEGER) "
            "WHERE m.run_id = ? AND m.key = ? AND p.status = 'running'))",
            (CANCEL_KEY, run_id, run_id, PARENT_KEY),
        ).fetchone()
        return row is not None

    def mark_cancelled(self, run_id: int) -> None:
        """Finish a stopped run: its unfinished steps and the run become ``cancelled``."""
        self.close_run(run_id, "cancelled")

    def cancel_orphan(self, run_id: int, pid: str, token: str) -> bool:
        """Mark a running run ``cancelled`` if the process that is gone still owns it:
        ``--resume`` may have taken the run over in the meantime."""
        with self._transaction():
            meta = self.meta(run_id)
            if self.run_status(run_id) != "running":
                return False
            if (meta.get(OWNER_PID), meta.get(OWNER_STARTED)) != (pid, token):
                return False
            self._close(run_id, "cancelled")
        return True

    def close_run(self, run_id: int, status: str) -> None:
        """Finish a run and its unfinished steps with ``status`` in one transaction."""
        with self._transaction():
            self._close(run_id, status)

    def _close(self, run_id: int, status: str) -> None:
        self._db.execute(
            "UPDATE run_steps SET status = ?, updated_at = ? "
            "WHERE run_id = ? AND status = 'running'",
            (status, datetime.now(UTC).timestamp(), run_id),
        )
        self.finish_run(run_id, status)

    # ----------------------------------------------------------------- costs
    def isolated_attempts(
        self, provider: ProviderName, start: datetime, end: datetime
    ) -> tuple[str, list[AttemptRecord]] | None:
        """One run between observations. Even a finished parallel run taints a delta. A run
        without an end from days ago has crashed; it must not stop the measuring for good."""
        rows = self._db.execute(
            """SELECT id, mode FROM runs WHERE created_at <= ?
               AND (finished_at >= ? OR (finished_at IS NULL AND created_at >= ?)) LIMIT 2""",
            (end.timestamp(), start.timestamp(), start.timestamp() - 86_400),
        ).fetchall()
        if len(rows) != 1:
            return None
        row = rows[0]
        calls = [
            a
            for a in self.attempts(row["id"], requested=True)
            if a.provider == provider and start <= a.started_at <= end
        ]
        return row["mode"], calls

    def record_cost_sample(
        self,
        provider: ProviderName,
        model: str,
        effort: str,
        pool: str,
        delta: float,
        *,
        kind: str = "run",
    ) -> None:
        self._db.execute(
            """INSERT INTO cost_samples (provider, model, effort, pool, delta, observed_at, kind)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (provider, model, effort, pool, delta, datetime.now(UTC).timestamp(), kind),
        )

    def cost_samples(
        self,
        provider: ProviderName,
        model: str,
        effort: str,
        limit: int = 50,
        *,
        kind: str | None = None,
    ) -> list[float]:
        """Most recent ``limit`` deltas, oldest first."""
        rows = self._db.execute(
            """SELECT delta FROM (SELECT id, delta FROM cost_samples
                                  WHERE provider = ? AND model = ? AND effort = ?
                                    AND (? IS NULL OR kind = ?)
                                  ORDER BY id DESC LIMIT ?) ORDER BY id""",
            (provider, model, effort, kind, kind, limit),
        ).fetchall()
        return [float(row["delta"]) for row in rows]

    def _transaction(self) -> _Transaction:
        return _Transaction(self._db)


class _Transaction:
    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db

    def __enter__(self) -> None:
        self._db.execute("BEGIN IMMEDIATE")

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._db.execute("ROLLBACK" if exc_type is not None else "COMMIT")
