from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from orchestra.core.models import AttemptRecord, QuotaSnapshot, QuotaWindow
from orchestra.core.state import SCHEMA_VERSION, StateStore


@pytest.fixture
def store(tmp_path: Path) -> Iterator[StateStore]:
    with StateStore(tmp_path / "nested" / "state.sqlite3") as opened:
        yield opened


def test_fresh_database_is_migrated_and_uses_wal(store: StateStore) -> None:
    assert store.schema_version == SCHEMA_VERSION
    raw = sqlite3.connect(store.path)
    try:
        assert raw.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        raw.close()


def test_reopening_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "s.sqlite3"
    with StateStore(path) as first:
        run_id = first.start_run("ask")
    with StateStore(path) as second:
        assert second.run_status(run_id) == "running"


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "future.sqlite3"
    raw = sqlite3.connect(path)
    try:
        raw.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    finally:
        raw.close()
    with pytest.raises(RuntimeError, match="Upgrade ai-orchestra"):
        StateStore(path)


def test_runs_and_attempts(store: StateStore) -> None:
    run_id = store.start_run("review")
    attempt = AttemptRecord(
        run_id=run_id,
        provider="codex",
        model="gpt-6.2-sol",
        effort="medium",
        role="critic",
        outcome="success",
        duration_s=12.5,
    )
    store.record_attempt(attempt)
    store.finish_run(run_id, "done")
    assert store.run_status(run_id) == "done"
    [stored] = store.attempts(run_id)
    assert stored.model_dump(exclude={"started_at"}) == attempt.model_dump(exclude={"started_at"})
    assert abs((stored.started_at - attempt.started_at).total_seconds()) < 0.01


def test_unknown_run_is_an_error(store: StateStore) -> None:
    with pytest.raises(KeyError):
        store.finish_run(999, "done")
    with pytest.raises(KeyError):
        store.run_status(999)


def test_foreign_keys_are_enforced(store: StateStore) -> None:
    orphan = AttemptRecord(
        run_id=42, provider="codex", role="worker", outcome="failed", duration_s=1.0
    )
    with pytest.raises(sqlite3.IntegrityError):
        store.record_attempt(orphan)


def test_latest_quota_returns_newest_snapshot_per_pool(store: StateStore) -> None:
    now = datetime.now(UTC)
    reset = now + timedelta(hours=3)
    old = QuotaSnapshot(
        provider="antigravity",
        pool="Gemini Models",
        windows=(QuotaWindow(kind="5h", used_fraction=0.5),),
        observed_at=now - timedelta(minutes=10),
        source="agy usage --json",
    )
    new = QuotaSnapshot(
        provider="antigravity",
        pool="Gemini Models",
        windows=(
            QuotaWindow(kind="5h", used_fraction=0.0, resets_at=reset),
            QuotaWindow(kind="weekly", used_fraction=None),
        ),
        observed_at=now,
        source="agy usage --json",
    )
    other_pool = QuotaSnapshot(
        provider="antigravity",
        pool="Claude and GPT models",
        windows=(QuotaWindow(kind="weekly", used_fraction=0.25),),
        observed_at=now,
        source="agy usage --json",
    )
    for snapshot in (old, new, other_pool):
        store.record_quota(snapshot)
    latest = {snap.pool: snap for snap in store.latest_quota("antigravity")}
    assert set(latest) == {"Gemini Models", "Claude and GPT models"}
    gemini = latest["Gemini Models"]
    assert [w.kind for w in gemini.windows] == ["5h", "weekly"]
    assert gemini.windows[0].remaining_fraction == 1.0
    assert gemini.windows[1].used_fraction is None  # unknown stays unknown
    assert gemini.windows[0].resets_at is not None
    assert abs((gemini.windows[0].resets_at - reset).total_seconds()) < 0.01
    assert store.latest_quota("codex") == []


def test_quota_window_rejects_out_of_range() -> None:
    with pytest.raises(ValidationError):
        QuotaWindow(kind="5h", used_fraction=1.5)


def test_snapshot_requires_timezone() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        QuotaSnapshot(
            provider="codex",
            pool="codex",
            windows=(),
            observed_at=datetime(2026, 12, 13, 12, 0),  # naive on purpose
            source="test",
        )


def test_records_are_immutable_and_strict() -> None:
    window = QuotaWindow(kind="5h")
    with pytest.raises(ValidationError):
        window.kind = "weekly"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        QuotaWindow.model_validate({"kind": "5h", "surprise": 1})
