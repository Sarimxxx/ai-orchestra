"""``run --escalate``: a cheap tier first, a stronger one only when the tests fail."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from orchestra import escalate
from orchestra.cli import main
from orchestra.core.config import Settings
from orchestra.core.errors import NoAgentError, OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes.run import RunEngine, RunReport, StepLog
from orchestra.providers import Antigravity, ClaudeCode, Codex, Provider
from orchestra.roles import parse_role
from orchestra.routing.pools import PoolView
from orchestra.routing.router import Router
from orchestra.workspace import VerifyResult
from tests.unit.test_batch import CHECK, _write_config
from tests.unit.test_run import CHECK as CHECK_ARGV
from tests.unit.test_run import make, repo

__all__ = ["repo"]

TIERS = {
    "quick": ["codex:gpt-6-luna@high"],
    "standard": ["claude-code:sonnet@medium"],
    "deep": ["codex:gpt-6.3-astra@medium"],
}


def _settings(tmp_path: Path, **roles: str) -> Settings:
    return Settings.model_validate(
        {
            "state_dir": str(tmp_path / "state"),
            "roles": {"worker": "auto", "critic": "agy", "planner": "agy", **roles},
            "routing": {"tiers": TIERS},
            "verify": {"commands": [CHECK_ARGV], "max_fixes": 1},
        }
    )


def _climb(
    tmp_path: Path,
    repo: Path,
    *,
    codex: str = "solve",
    claude: str | None = "solve",
    mode: str = "auto",
    start: Any = "quick",
    dry_run: bool = False,
) -> tuple[escalate.EscalationReport, StateStore]:
    providers: dict[str, Provider] = {"codex": make(Codex, codex), "antigravity": make(Antigravity)}
    if claude is not None:
        providers["claude-code"] = make(ClaudeCode, claude)
    store = StateStore(tmp_path / "s.sqlite3")
    engine = RunEngine(_settings(tmp_path), providers, store)  # type: ignore[arg-type]
    try:
        found = asyncio.run(
            escalate.run_escalation(
                engine, mode, "make f return 2", repo, start=start, dry_run=dry_run
            )
        )
    except BaseException:
        store.close()
        raise
    return found, store


def _prompts(rung: escalate.Rung) -> str:
    assert rung.report is not None and rung.report.worktree
    return (Path(rung.report.worktree) / "prompts.log").read_text(encoding="utf-8")


def test_ladder_closes_on_error(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pick = Mock(side_effect=NoAgentError("no planner"))
    monkeypatch.setattr(escalate.autoroute, "pick_one", pick)
    with pytest.raises(NoAgentError, match="no planner"):
        _climb(tmp_path, repo)
    with StateStore(tmp_path / "s.sqlite3") as store:
        [parent] = store.list_runs(mode_prefix="escalate:")
        assert parent.status == "failed"


def test_a_cheap_success_never_climbs(tmp_path: Path, repo: Path) -> None:
    found, store = _climb(tmp_path, repo)
    with store:
        assert found.status == "done", found.notes
        assert [rung.tier for rung in found.rungs] == ["quick"]
        winner = found.winner
        assert winner is not None and str(winner.worker) == "codex:gpt-6-luna@high"
        meta = store.meta(found.escalation_id or 0)
        assert meta["winner.tier"] == "quick"
        assert store.run_status(found.escalation_id or 0) == "done"
        assert winner.report is not None and winner.report.commit
        assert "PREVIOUS-ATTEMPT" not in _prompts(winner)


def test_failed_tests_climb_with_the_failure_log(tmp_path: Path, repo: Path) -> None:
    found, store = _climb(tmp_path, repo, codex="stubborn")
    with store:
        assert found.status == "done", found.notes
        quick, standard = found.rungs
        assert quick.status == "failed" and standard.passed
        assert str(standard.worker) == "claude-code:sonnet@medium"
        assert found.plan is not None and found.plan.summary == "agy plan"
        planners = [a for a in store.attempts(found.escalation_id or 0) if a.role == "planner"]
        assert len(planners) == 1, "the plan is written once for the whole ladder"
        meta = store.meta(found.escalation_id or 0)
        assert meta["winner.tier"] == "standard"
        assert meta["rung.quick"].startswith("failed · run ")
        assert standard.report is not None and quick.report is not None
        assert quick.report.branch != standard.report.branch, "each rung has its own worktree"
        child = store.meta(standard.report.run_id or 0)
        assert child["escalate"] == str(found.escalation_id)
        assert child["escalate.tier"] == "standard"
        assert "Tier quick, worker codex:gpt-6-luna@high: failed." in child["hint"]
    log = _prompts(standard)
    assert "BEGIN-DATA PREVIOUS-ATTEMPT" in log
    assert "still failing after 1 repair round(s)" in log


def test_every_tier_failing_keeps_the_branches(tmp_path: Path, repo: Path) -> None:
    found, store = _climb(tmp_path, repo, codex="stubborn", claude="stubborn")
    with store:
        assert found.status == "failed" and found.winner is None
        assert [rung.tier for rung in found.rungs] == ["quick", "standard", "deep"]
        assert [str(rung.worker) for rung in found.rungs][-1] == "codex:gpt-6.3-astra@medium"
        assert "winner" not in store.meta(found.escalation_id or 0)
        assert store.run_status(found.escalation_id or 0) == "failed"
    assert "Tier standard, worker claude-code:sonnet@medium" in _prompts(found.rungs[-1])
    assert (repo / "app.py").read_text(encoding="utf-8").endswith("return 1\n")


def test_a_tier_without_agents_is_skipped(tmp_path: Path, repo: Path) -> None:
    found, store = _climb(tmp_path, repo, codex="stubborn", claude=None)
    with store:
        quick, standard, deep = found.rungs
        assert standard.status == "skipped" and standard.worker is None
        assert "provider not enabled" in standard.skipped
        assert any(note.startswith("standard skipped:") for note in found.notes)
        assert store.meta(found.escalation_id or 0)["rung.standard"].startswith("skipped:")
        assert deep.report is not None and quick.report is not None
        assert "Tier quick" in store.meta(deep.report.run_id or 0)["hint"]


def test_dry_run_shows_the_ladder_and_runs_nothing(tmp_path: Path, repo: Path) -> None:
    found, store = _climb(tmp_path, repo, dry_run=True, start="standard")
    with store:
        assert found.status == "dry-run" and found.escalation_id is None
        assert [(rung.tier, str(rung.worker)) for rung in found.rungs] == [
            ("standard", "claude-code:sonnet@medium"),
            ("deep", "codex:gpt-6.3-astra@medium"),
        ]
        assert all(rung.status == "dry-run" for rung in found.rungs)
        assert store.list_runs() == []


def test_a_failed_plan_stops_before_any_rung(tmp_path: Path, repo: Path) -> None:
    providers: dict[str, Provider] = {
        "codex": make(Codex, "garbage"),  # it would take over the plan
        "antigravity": make(Antigravity, "garbage"),
    }
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(_settings(tmp_path), providers, store)  # type: ignore[arg-type]
        found = asyncio.run(escalate.run_escalation(engine, "auto", "x", repo))
        assert found.status == "failed" and not found.rungs
        assert found.notes[0].startswith("no shared plan")


def test_only_writing_modes_and_lower_tiers(tmp_path: Path, repo: Path) -> None:
    with pytest.raises(OrchestraError, match="nothing to escalate"):
        _climb(tmp_path, repo, mode="plan")
    with pytest.raises(OrchestraError, match="quick or standard"):
        escalate.ladder("deep")
    assert escalate.ladder() == ("quick", "standard", "deep")


def test_a_pinned_worker_climbs_its_own_models(tmp_path: Path) -> None:
    config = Settings.model_validate({"roles": {"worker": "codex"}})
    router = Router(config, {}, available={"codex", "claude-code", "antigravity"})
    assert str(router.decide("worker", "quick").chosen.role) == str(  # type: ignore[union-attr]
        parse_role("codex").with_defaults()
    ), "without the ladder a pinned role ignores the tier"
    picked = [
        router.decide("worker", tier, climb=True).chosen.role.model  # type: ignore[union-attr]
        for tier in escalate.TIERS
    ]
    assert picked == ["gpt-6-luna", "gpt-6.2-sol", "gpt-6.3-astra"]
    lone = Settings.model_validate({"roles": {"worker": "copilot"}, "routing": {"tiers": TIERS}})
    router = Router(lone, {}, available={"copilot"})
    decision = router.decide("worker", "quick", climb=True)
    assert decision.chosen is not None and decision.chosen.role.provider == "copilot"
    worker, why = escalate._pick(router, "deep", [decision.chosen.role])
    assert worker is None and "already chosen" in why


def test_a_blocked_pool_is_never_topped_up(tmp_path: Path) -> None:
    blocked = PoolView("codex", "codex", "blocked", "5h window at 100%")
    router = Router(_settings(tmp_path), {("codex", "codex"): blocked}, available={"codex"})
    worker, why = escalate._pick(router, "quick", [])
    assert worker is None and "blocked" in why and "paid overflow is never used" in why


def test_failure_log_keeps_the_tail_of_the_test_log() -> None:
    report = RunReport(7, "auto", "t", "failed", steps=[StepLog("implement", "failed", "boom")])
    report.verification = VerifyResult(False, "head\n" + "x" * 9000 + "\nLAST LINE", ("pytest",))
    rung = escalate.Rung("quick", parse_role("codex"), report)
    log = escalate.failure_log(rung)
    assert "step implement: boom" in log and log.endswith("LAST LINE")
    assert "[… start cut]" in log and "head" not in log
    assert escalate.headline(rung) == "implement: boom"
    crashed = escalate.Rung("standard", parse_role("claude"), error="no agent for critic")
    assert crashed.status == "error"
    assert escalate.headline(crashed) == "no agent for critic"
    assert "error: no agent for critic" in escalate.failure_log(crashed)


def test_cli_escalate(tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write_config(tmp_path)  # worker pinned to codex: it climbs codex's own models
    base = ["run", "--cwd", str(repo), "--verify", CHECK, "--escalate"]
    assert main([*base, "--dry-run", "make f return 2"]) == 0
    out = capsys.readouterr().out
    assert "dry escalation" in out and "gpt-6.3-astra" in out
    code = main([*base, "--json", "make f return 2"])
    found = json.loads(capsys.readouterr().out)
    assert code == 0, found
    assert found["status"] == "done" and found["tier"] == "quick"
    assert [r["tier"] for r in found["rungs"]] == ["quick"]
    assert found["winner"] == found["rungs"][0]["run_id"]
    assert main([*base, "make f return 2"]) == 0
    out = capsys.readouterr().out
    assert "Solved on tier quick by codex:gpt-6-luna" in out and "git diff HEAD..." in out
    with pytest.raises(SystemExit):  # deep is the top: nowhere to climb
        main(["run", "--escalate", "--escalate-from", "deep", "x"])
    capsys.readouterr()
    assert main(["run", "--escalate", "--race", "codex,claude", "x"]) == 2
    assert "cannot be combined with --escalate" in capsys.readouterr().err
    assert main(["run", "--escalate", "--resume", "1"]) == 2
    assert "--escalate cannot be combined with --resume" in capsys.readouterr().err
