from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from orchestra import estimate
from orchestra.cli import main
from orchestra.core.config import Verify
from orchestra.core.state import StateStore
from orchestra.modes.pipelines import BUILTIN_MODES
from orchestra.roles import RoleSpec
from orchestra.routing.pools import PoolView

FAKE = Path(__file__).resolve().parent.parent / "helpers" / "fake_cli.py"

CODEX = RoleSpec("codex", "gpt-x", "high")
CLAUDE = RoleSpec("claude-code", "sonnet", "medium")
FREE = RoleSpec("opencode", "opencode/big-pickle-free")
ROLES = {"planner": CODEX, "scout": CODEX, "worker": CODEX, "critic": CLAUDE}


@pytest.fixture
def store(tmp_path: Path) -> Iterator[StateStore]:
    with StateStore(tmp_path / "own.sqlite3") as opened:
        yield opened


def counts(mode: str, verify: Verify | None = None) -> dict[str, tuple[int, int]]:
    calls = estimate.mode_calls(BUILTIN_MODES[mode], ROLES, verify or Verify())
    return {call.label: (call.low, call.high) for call in calls}


def test_mode_calls_for_builtin_modes() -> None:
    assert counts("auto") == {"planner": (1, 1), "worker": (1, 3), "critic": (1, 3)}
    assert counts("fix") == {"worker": (2, 4), "critic": (1, 3)}
    assert counts("docs") == {"worker": (1, 3), "critic": (1, 3)}
    assert counts("plan") == {"planner": (1, 1)}
    assert counts("research") == {"scout": (1, 1)}


def test_mode_calls_follow_verify_settings() -> None:
    assert counts("auto", Verify(critic="on-failure", max_fixes=1))["critic"] == (0, 2)
    assert "critic" not in counts("auto", Verify(critic="never"))
    assert counts("auto", Verify(max_fixes=0))["worker"] == (1, 1)
    no_critic = estimate.mode_calls(BUILTIN_MODES["auto"], {"worker": CODEX}, Verify())
    assert [c.label for c in no_critic] == ["worker"]


def test_handoff_note_says_what_the_numbers_leave_out(store: StateStore) -> None:
    note = estimate.handoff_note(ROLES, Verify())
    assert len(note) == 1 and "up to 2 more call(s)" in note[0]
    assert estimate.handoff_note(ROLES, Verify(handoff=False)) == []
    assert estimate.handoff_note(ROLES, Verify(max_fixes=0)) == []
    assert estimate.handoff_note({"planner": CODEX}, Verify()) == []
    found = estimate.build("run", [], store, {}, notes=note)
    assert found.as_json()["notes"] == note
    assert estimate.render(found)[-1] == f"note: {note[0]}"


def test_build_prices_pools(store: StateStore) -> None:
    store.record_cost_sample("codex", "gpt-x", "high", "codex", 0.02)
    store.record_cost_sample("codex", "gpt-x", "high", "codex", 0.02)
    calls = [
        estimate.Call("worker", CODEX, 1, 3),
        estimate.Call("critic", CLAUDE, 1, 1),
        estimate.Call("scout", FREE, 1, 1),
    ]
    pools = {("codex", "codex"): PoolView("codex", "codex", "normal", "", used_5h=0.40)}
    found = estimate.build("run", calls, store, pools)
    worker, critic, scout = found.lines
    assert worker.per_call == pytest.approx(0.02)
    assert worker.calls == "1-3"
    assert worker.cost == "≈2%/call (2 samples)"
    assert critic.cost == "? (no sample yet)"
    assert scout.cost == "free"
    codex, claude, opencode = found.pools
    assert (codex.low, codex.high) == (pytest.approx(0.02), pytest.approx(0.06))
    assert codex.change == "+≈2%-6%"
    assert codex.after == "≈42%-46%"
    assert (claude.change, claude.after, claude.used_now) == ("+?", None, None)
    assert (opencode.change, opencode.after) == ("free", None)
    text = "\n".join(estimate.render(found))
    assert "estimate: run (no agent is called)" in text
    assert "codex / codex: now 40%, +≈2%-6%  → ≈42%-46%" in text
    assert "claude-code / claude: now ?, +?" in text
    data = found.as_json()
    assert data["calls"][0] == {
        "label": "worker",
        "role": "codex:gpt-x@high",
        "pool": "codex",
        "min": 1,
        "max": 3,
        "share_per_call": pytest.approx(0.02),
        "samples": 2,
        "free": False,
    }
    assert data["pools"][2]["free"] is True


def test_partly_unknown_pool_says_so(store: StateStore) -> None:
    store.record_cost_sample("codex", "gpt-x", "high", "codex", 0.001)
    calls = [estimate.Call("worker", CODEX, 1, 1), estimate.Call("other", RoleSpec("codex"), 0, 1)]
    [pool] = estimate.build("x", calls, store, {}).pools
    assert pool.change == "+<1% +?"
    assert pool.after is None  # no quota read for the pool
    assert estimate.build("x", [], store, {}).pools == []
    assert estimate.render(estimate.build("x", [], store, {})) == [
        "estimate: x (no agent is called)"
    ]


@pytest.fixture
def fake_config(tmp_path: Path) -> None:
    lines = []
    for section, binary in (
        ("claude_code", "claude"),
        ("codex", "codex"),
        ("antigravity", "agy"),
        ("copilot", "copilot"),
        ("opencode", "opencode"),
    ):
        lines += [
            f"[providers.{section}]",
            f"executable = ['{sys.executable}', '{FAKE}', '{binary}', 'ok']",
        ]
    path = tmp_path / "config" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def no_runs(tmp_path: Path) -> bool:
    with StateStore(tmp_path / "state" / "state.sqlite3") as opened:
        return opened.list_runs() == []


@pytest.mark.usefixtures("fake_config")
def test_cli_estimate_calls_no_agent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ORCHESTRA_DEPTH", "1")  # estimating is allowed inside an agent
    assert main(["ask", "--estimate"]) == 0
    out = capsys.readouterr().out
    assert "estimate: ask" in out
    assert "worker" in out
    assert main(["ask", "--estimate", "--provider", "codex", "--model", "gpt-x"]) == 0
    assert "codex:gpt-x" in capsys.readouterr().out
    assert main(["council", "--estimate", "--json"]) == 0
    labels = [c["label"] for c in json.loads(capsys.readouterr().out)["calls"]]
    assert labels == ["member 1", "member 2", "synthesizer"]
    assert (
        main(["council", "--estimate", "--synthesizer", "none", "--members", "codex,claude"]) == 0
    )
    assert "synthesizer" not in capsys.readouterr().out
    assert main(["run", "--estimate", "--mode", "plan", "--json"]) == 0
    planned = json.loads(capsys.readouterr().out)
    assert [c["label"] for c in planned["calls"]] == ["planner"]
    assert planned["notes"] == [], "a read-only mode has no worker to hand off"
    assert main(["run", "--estimate", "--mode", "docs"]) == 0
    assert "another vendor may take over" in capsys.readouterr().out
    assert main(["run", "--estimate", "--mode", "docs", "--no-handoff"]) == 0
    assert "another vendor" not in capsys.readouterr().out
    assert main(["run", "--estimate", "--max-fixes", "0", "--mode", "docs"]) == 0
    assert "1 call(s)" in capsys.readouterr().out
    assert no_runs(tmp_path)


@pytest.mark.usefixtures("fake_config")
def test_cli_estimate_errors(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--estimate", "--resume", "3"]) == 2
    assert "--resume" in capsys.readouterr().err
    assert main(["run", "--estimate", "--mode", "nope"]) == 2
    assert "unknown mode" in capsys.readouterr().err
    assert main(["ask", "--estimate", "--model", "x"]) == 2
    assert "explicit --provider" in capsys.readouterr().err


def test_run_cost_excludes_ask(store: StateStore) -> None:
    store.record_cost_sample("codex", "gpt-x", "high", "codex", 0.8, kind="ask")
    store.record_cost_sample("codex", "gpt-x", "high", "codex", 0.02, kind="run")
    calls = [estimate.Call("worker", CODEX, 1, 1)]
    [line] = estimate.build("run auto", calls, store, {}).lines
    assert line.per_call == 0.02 and line.samples == 1
    assert estimate.build("ask", calls, store, {}).lines[0].per_call == 0.8


@pytest.mark.usefixtures("fake_config")
def test_composite_estimates(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    tasks = tmp_path / "tasks.txt"
    tasks.write_text("plan: first\ndocs: second\n", encoding="utf8")

    def calls(*args: str) -> list[dict[str, object]]:
        assert main([*args, "--estimate", "--json"]) == 0
        return list(json.loads(capsys.readouterr().out)["calls"])

    racing = calls("run", "--race", "codex,claude")
    assert [c["label"] for c in racing].count("planner") == 1
    assert len([c for c in racing if "worker" in str(c["label"])]) == 2
    assert racing[-1]["label"] == "judge" and racing[-1]["min"] == 0
    ladder = calls("run", "--escalate", "--escalate-from", "standard")
    assert [c["min"] for c in ladder if "worker" in str(c["label"])] == [1, 0]
    assert len(calls("batch", str(tasks))) == 3
    assert len(calls("run", "-t", "a", "-t", "b", "--parallel", "2")) == 6
    assert no_runs(tmp_path)


@pytest.mark.parametrize("parallel", [True, False])
def test_cost_between_reads(store: StateStore, parallel: bool) -> None:
    from datetime import timedelta

    from orchestra.core.models import AttemptRecord, QuotaSnapshot, QuotaWindow
    from orchestra.routing.costmodel import CostModel

    def sample(used: float) -> QuotaSnapshot:
        return QuotaSnapshot(
            provider="codex",
            pool="codex",
            source="test",
            windows=(QuotaWindow(kind="5h", used_fraction=used),),
        )

    before = sample(0.1)
    before = before.model_copy(update={"observed_at": before.observed_at - timedelta(seconds=1)})
    crashed = store.start_run("run:fix")  # days ago, and nobody ever closed it
    store._db.execute("UPDATE runs SET created_at = created_at - 200000 WHERE id = ?", (crashed,))
    run = store.start_run("run:auto")
    other = store.start_run("run:docs") if parallel else None
    store.record_attempt(
        AttemptRecord(
            run_id=run,
            provider="codex",
            model="gpt-x",
            effort="high",
            role="worker",
            duration_s=0,
            outcome="success",
        )
    )
    store.finish_run(run, "done")
    if other:
        store.finish_run(other, "done")
    CostModel(store).observe(before, sample(0.14))
    assert store.cost_samples("codex", "gpt-x", "high") == (
        [] if parallel else [pytest.approx(0.04)]
    )
