from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from orchestra import history
from orchestra.cli import main
from orchestra.core.models import AttemptRecord, Outcome
from orchestra.core.state import StateStore
from orchestra.providers.opencode import OpenCode

STATE = "state"


@pytest.fixture
def store(tmp_path: Path) -> Iterator[StateStore]:
    # the same file the CLI opens (ORCHESTRA_STATE_DIR is tmp_path/state in tests)
    with StateStore(tmp_path / STATE / "state.sqlite3") as opened:
        yield opened


def attempt(
    run_id: int,
    provider: str,
    model: str | None = None,
    effort: str | None = None,
    *,
    outcome: Outcome = "success",
    seconds: float = 10.0,
    error: str | None = None,
) -> AttemptRecord:
    return AttemptRecord(
        run_id=run_id,
        provider=provider,
        model=model,
        effort=effort,
        role="worker",
        outcome=outcome,
        duration_s=seconds,
        error=error,
        started_at=datetime.now(UTC) - timedelta(seconds=seconds),
    )


def test_list_runs_rolls_up_attempts(store: StateStore) -> None:
    first = store.start_run("ask")
    store.record_attempt(attempt(first, "codex", seconds=4))
    store.record_attempt(attempt(first, "claude-code", seconds=6))
    store.record_attempt(attempt(first, "codex", seconds=1))
    store.finish_run(first, "done")
    second = store.start_run("run:fix")
    store.set_meta(second, "branch", "orchestra/2-x")
    runs = store.list_runs()
    assert [r.id for r in runs] == [second, first]
    newest, oldest = runs
    assert (newest.calls, newest.providers, newest.branch) == (0, (), "orchestra/2-x")
    assert newest.status == "running"
    assert newest.finished_at is None
    assert oldest.calls == 3
    assert oldest.agent_seconds == pytest.approx(11.0)
    assert oldest.providers == ("claude-code", "codex")
    assert oldest.finished_at is not None
    assert store.get_run(first) == oldest
    with pytest.raises(KeyError):
        store.get_run(999)


def test_list_runs_filters_by_literal_prefix(store: StateStore) -> None:
    for mode in ("ask", "ask:worker", "run:fix", "bench:solo", "run_x"):
        store.start_run(mode)
    modes = lambda **kw: [r.mode for r in store.list_runs(**kw)]  # noqa: E731
    assert modes(mode_prefix="ask") == ["ask:worker", "ask"]
    assert modes(mode_prefix="run_") == ["run_x"]  # "_" is not a wildcard
    assert "bench:solo" not in modes(exclude_prefix="bench:")
    assert modes(limit=2) == ["run_x", "bench:solo"]


def test_recent_hides_bench_unless_asked(store: StateStore) -> None:
    store.start_run("bench:solo")
    store.start_run("ask")
    assert [r.mode for r, _ in history.recent(store, limit=10)] == ["ask"]
    assert [r.mode for r, _ in history.recent(store, limit=10, mode="bench")] == ["bench:solo"]


def test_cost_estimate(store: StateStore) -> None:
    run = store.start_run("council")
    store.record_cost_sample("codex", "gpt-x", "high", "codex", 0.04)
    store.record_cost_sample("antigravity", "", "", "Gemini Models", 0.001)
    attempts = [
        attempt(run, "codex", "gpt-x", "high"),
        attempt(run, "codex", "gpt-x", "high", outcome="quota"),
        attempt(run, "codex", "gpt-x", "high", outcome="policy"),  # never started
        attempt(run, "claude-code", "claude-sonnet-5-5"),  # no sample yet
        attempt(run, "opencode", "opencode/big-pickle-free"),
        attempt(run, "opencode", None),  # the default model is a free one
        attempt(run, "antigravity"),
        attempt(run, "manual"),
    ]
    cost = history.estimate_cost(store, attempts)
    assert cost.by_provider == {
        "codex": pytest.approx(0.08),
        "antigravity": pytest.approx(0.001),
    }
    assert cost.free == ("manual", "opencode")
    assert cost.unknown == ("claude-code",)
    assert (
        cost.describe() == "antigravity <1%, codex ≈8%, manual free, opencode free, claude-code ?"
    )
    assert cost.as_json()["unknown"] == ["claude-code"]
    assert history.estimate_cost(store, []).describe() == "—"


def test_paid_opencode_model_is_not_free(store: StateStore) -> None:
    run = store.start_run("ask")
    assert not OpenCode.is_free_model("openrouter/some-paid-model")
    assert OpenCode.is_free_model("openrouter/some-model:free")
    cost = history.estimate_cost(store, [attempt(run, "opencode", "anthropic/claude-x")])
    assert cost.unknown == ("opencode",)


def test_formatting_helpers() -> None:
    assert history.format_seconds(None) == "—"
    assert history.format_seconds(5.4) == "5s"
    assert history.format_seconds(332) == "5m32s"
    assert history.local_time(None) == "—"
    assert history.one_line("a\n  b\tc", 10) == "a b c"
    assert history.one_line("x" * 20, 10) == "x" * 9 + "…"


def test_cli_history_empty(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["history"]) == 0
    assert "no runs yet" in capsys.readouterr().out
    assert main(["history", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def fill(store: StateStore) -> int:
    run = store.start_run("run:fix")
    for key, value in {
        "task": "fix the\nbug",
        "branch": "orchestra/1-fix",
        "commit": "abc1234",
        "role.worker": "codex:gpt-x@high",
        "plan": "{}",
    }.items():
        store.set_meta(run, key, value)
    store.set_step(run, 0, "implement", "done", "edited\nfiles")
    store.record_attempt(attempt(run, "codex", "gpt-x", "high", seconds=75))
    store.record_attempt(
        attempt(run, "codex", "gpt-x", "high", outcome="quota", error="limit\nhit")
    )
    store.finish_run(run, "done")
    return run


def test_cli_history_list_and_detail(store: StateStore, capsys: pytest.CaptureFixture[str]) -> None:
    run = fill(store)
    assert main(["history"]) == 0
    out = capsys.readouterr().out
    assert "run:fix" in out
    assert "orchestra/1-fix" in out
    assert "codex ?" in out

    assert main(["history", str(run)]) == 0
    out = capsys.readouterr().out
    assert f"=== run {run} · run:fix · DONE" in out
    assert "task      fix the bug" in out
    assert "worker    codex:gpt-x@high" in out
    assert "[done   ] implement   edited files" in out
    assert "codex gpt-x  quota" in out
    assert "limit hit" in out
    assert "1m15s" in out
    assert "git diff HEAD...orchestra/1-fix" in out


def test_cli_history_json(store: StateStore, capsys: pytest.CaptureFixture[str]) -> None:
    run = fill(store)
    assert main(["history", "--json", "--mode", "run"]) == 0
    [row] = json.loads(capsys.readouterr().out)
    assert row["id"] == run
    assert row["calls"] == 2
    assert row["cost"] == {"window_share": {}, "free": [], "unknown": ["codex"]}
    assert main(["history", str(run), "--json"]) == 0
    detail = json.loads(capsys.readouterr().out)
    assert "plan" not in detail["meta"]
    assert detail["steps"][0]["kind"] == "implement"
    assert [a["outcome"] for a in detail["attempts"]] == ["success", "quota"]


def test_cli_history_unknown_run(store: StateStore, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["history", "42"]) == 2
    assert "no run with id 42" in capsys.readouterr().err
