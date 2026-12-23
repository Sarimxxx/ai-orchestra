"""``run --race``: agents of different vendors race; tests pick, a blind judge breaks ties."""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import MutableSequence
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from orchestra import race
from orchestra.cli import main
from orchestra.core.errors import NoAgentError, OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes.run import RunEngine, RunReport
from orchestra.providers import Antigravity, ClaudeCode, Codex, Provider
from orchestra.roles import parse_role, parse_roles
from orchestra.routing.pools import PoolView
from orchestra.routing.router import Router
from tests.unit.test_batch import CHECK, _write_config
from tests.unit.test_run import git, make, repo, settings

__all__ = ["repo"]

RACERS = parse_roles("codex,claude")


class _InOrder(random.Random):
    """Candidates keep the racers' order, so labels are predictable in tests."""

    def shuffle(self, x: MutableSequence[Any]) -> None:  # type: ignore[override]
        return None


def _race(
    tmp_path: Path,
    repo: Path,
    *,
    codex: str = "solve",
    claude: str = "solve",
    judge: str = "ok",
    mode: str = "auto",
    dry_run: bool = False,
) -> tuple[race.RaceReport, StateStore]:
    providers: dict[str, Provider] = {
        "codex": make(Codex, codex),
        "claude-code": make(ClaudeCode, claude),
        "antigravity": make(Antigravity, judge),
    }
    store = StateStore(tmp_path / "s.sqlite3")
    engine = RunEngine(settings(tmp_path), providers, store)  # type: ignore[arg-type]
    try:
        found = asyncio.run(
            race.run_race(
                engine, mode, "make f return 2", repo, RACERS, dry_run=dry_run, shuffle=_InOrder()
            )
        )
    except BaseException:
        store.close()
        raise
    return found, store


def _judge_prompt(repo: Path) -> str:
    return (repo / "prompts.log").read_text(encoding="utf-8").split("=== agy\n")[-1]


def test_racers_must_be_two_to_four_different_vendors() -> None:
    with pytest.raises(OrchestraError, match="2 to 4"):
        race.check_racers([])
    with pytest.raises(OrchestraError, match="2 to 4"):
        race.check_racers(parse_roles("codex"))
    with pytest.raises(OrchestraError, match="different vendors"):
        race.check_racers(parse_roles("codex,codex:gpt-6-luna"))
    race.check_racers(parse_roles("codex,claude,agy"))


@pytest.mark.parametrize("stage", ["pick_one", "_measure", "_decide", "_judge"])
def test_race_closes_on_error(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    if stage == "pick_one":
        monkeypatch.setattr(race.autoroute, stage, Mock(side_effect=NoAgentError("no planner")))
    else:
        monkeypatch.setattr(race, stage, AsyncMock(side_effect=ValueError("broken")))
    with pytest.raises((NoAgentError, ValueError), match=r"no planner|broken"):
        _race(tmp_path, repo)
    with StateStore(tmp_path / "s.sqlite3") as store:
        [parent] = store.list_runs(mode_prefix="race:")
        assert parent.status == "failed"


def test_cancelled_race_stays_cancelled(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def cancel(engine: RunEngine, run_id: int, *args: Any) -> None:
        engine.store.mark_cancelled(run_id)
        raise asyncio.CancelledError

    monkeypatch.setattr(RunEngine, "plan_only", cancel)
    with pytest.raises(asyncio.CancelledError):
        _race(tmp_path, repo)
    with StateStore(tmp_path / "s.sqlite3") as store:
        [parent] = store.list_runs()
        assert parent.status == "cancelled"


@pytest.mark.parametrize("dry_run", [False, True])
def test_racer_crash_is_local(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, dry_run: bool
) -> None:
    run = RunEngine.run

    async def crash(engine: RunEngine, *args: Any, **kwargs: Any) -> RunReport:
        if kwargs["worker"] == RACERS[0]:
            raise ValueError("broken\r\nsecond line")
        return await run(engine, *args, **kwargs)

    monkeypatch.setattr(RunEngine, "run", crash)
    found, store = _race(tmp_path, repo, dry_run=dry_run)
    store.close()
    failed, other = found.entries
    assert failed.error and failed.error.startswith("ValueError: broken")
    assert len(failed.error.splitlines()) == 1
    assert other.finished
    if not dry_run:
        assert found.winner == 1


@pytest.mark.parametrize("case", ["moved", "deleted", "missing", "valid"])
def test_race_requires_checked_commit(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    head = git(repo, "rev-parse", "HEAD")
    branch = "gone" if case == "deleted" else "main"

    async def run(engine: RunEngine, *args: Any, **kwargs: Any) -> RunReport:
        if kwargs["worker"] != RACERS[0]:
            raise OrchestraError("no other finisher")
        run_id = engine.open_run("run:auto")
        engine.store.set_meta(run_id, "base", head)
        if case != "missing":
            engine.store.set_meta(run_id, "proof.commit", "0" * 40 if case == "moved" else head)
        engine.finish(run_id, "done")
        return RunReport(run_id, "auto", "x", "done", branch=branch, proof="tests")

    diff = AsyncMock(return_value="+change")
    monkeypatch.setattr(RunEngine, "run", run)
    monkeypatch.setattr(race, "branch_diff", diff)
    found, store = _race(tmp_path, repo)
    store.close()
    if case == "valid":
        assert found.winner == 0 and found.entries[0].tested
        diff.assert_awaited_once_with(repo, head, head)
    else:
        assert not found.entries[0].tested and found.winner is None
        assert any(branch in note for note in found.notes)
        diff.assert_not_awaited()


def test_tests_pick_the_winner(tmp_path: Path, repo: Path) -> None:
    found, store = _race(tmp_path, repo, claude="stubborn")
    with store:
        assert found.status == "done", (found.notes, [e.report for e in found.entries])
        assert found.decided_by == "tests" and found.judge is None
        codex, claude = found.entries
        assert found.winner == 0 and codex.tested and not claude.tested
        assert claude.report is not None and claude.report.status == "failed"
        assert claude.repairs == 2
        assert codex.diff_lines == 2  # "-    return 1" / "+    return 2"
        assert found.plan is not None and found.plan.summary == "agy plan"
        meta = store.meta(found.race_id or 0)
        assert meta["winner"] == str(codex.report.run_id if codex.report else "")
        assert meta["decided_by"] == "tests"
        assert store.run_status(found.race_id or 0) == "done"
        for entry in found.entries:
            run_id = entry.report.run_id if entry.report else 0
            assert store.meta(run_id or 0)["race"] == str(found.race_id)
            assert "role.critic" not in store.meta(run_id or 0), "racers have no critic"
            assert (0, "plan", "done", "shared plan") in store.steps(run_id or 0)
        planners = [a for a in store.attempts(found.race_id or 0) if a.role == "planner"]
        assert len(planners) == 1, "the plan is written once for all racers"
    assert (repo / "app.py").read_text(encoding="utf-8").endswith("return 1\n")
    assert codex.report and codex.report.branch
    assert git(repo, "rev-parse", "--verify", codex.report.branch)


def test_a_tie_goes_to_the_blind_judge(tmp_path: Path, repo: Path) -> None:
    found, store = _race(tmp_path, repo, judge="judge-b")
    with store:
        assert found.decided_by == "judge" and found.winner == 1
        assert (found.judge or "").startswith("antigravity")
        assert found.reason == "agy prefers B"
        judged = [a for a in store.attempts(found.race_id or 0) if a.role == "judge"]
        assert len(judged) == 1
    prompt = _judge_prompt(repo)
    assert "CANDIDATE-A" in prompt and "CANDIDATE-B" in prompt
    assert "codex" not in prompt.lower() and "claude" not in prompt.lower(), "judge must be blind"


def test_a_bad_verdict_falls_back_to_the_smaller_effort(tmp_path: Path, repo: Path) -> None:
    found, store = _race(tmp_path, repo, codex="buggy", judge="judge-bad")
    store.close()
    assert found.decided_by == "fallback"
    assert found.winner == 1, "claude needed no repair round"
    assert any("unknown label 'Z'" in note for note in found.notes)


def test_dry_run_starts_nothing(tmp_path: Path, repo: Path) -> None:
    found, store = _race(tmp_path, repo, dry_run=True)
    with store:
        assert found.status == "dry-run" and found.race_id is None
        assert [e.report.roles["worker"] for e in found.entries if e.report] == [
            "codex",
            "claude-code",
        ]
        assert store.list_runs() == []


def test_only_writing_modes_race(tmp_path: Path, repo: Path) -> None:
    with pytest.raises(OrchestraError, match="nothing to race"):
        _race(tmp_path, repo, mode="plan")


def test_blocked_racers_drop_out_and_two_are_needed(tmp_path: Path) -> None:
    config = settings(tmp_path)
    blocked = PoolView("codex", "codex", "blocked", "5h window at 100%")
    router = Router(config, {("codex", "codex"): blocked}, available={"codex", "claude-code"})
    notes: list[str] = []
    with pytest.raises(NoAgentError) as caught:
        race._ready(router, RACERS, notes)
    assert caught.value.parked, "no quota parks the race: no paid overflow"
    assert "pool blocked" in notes[0]
    router = Router(config, {}, available={"codex"})
    with pytest.raises(NoAgentError) as caught:
        race._ready(router, RACERS, [])
    assert not caught.value.parked
    three = [*RACERS, parse_role("agy")]
    open_router = Router(config, {}, available={"codex", "claude-code", "antigravity"})
    assert race._ready(open_router, three, []) == three


def test_cli_race(tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write_config(tmp_path)
    base = ["run", "--cwd", str(repo), "--verify", CHECK, "--race", "codex,claude"]
    assert main([*base, "--dry-run", "make f return 2"]) == 0
    assert "dry race" in capsys.readouterr().out
    code = main([*base, "--json", "make f return 2"])
    found = json.loads(capsys.readouterr().out)
    assert code == 0, found
    assert found["status"] == "done" and found["decided_by"] == "judge"
    assert found["judge"].startswith("antigravity")
    assert [r["racer"] for r in found["racers"]] == ["codex", "claude-code"]
    assert all(r["tested"] for r in found["racers"])
    assert found["winner"] in {r["run_id"] for r in found["racers"]}
    assert main([*base, "make f return 2"]) == 0
    out = capsys.readouterr().out
    assert "WIN " in out and "Winner by judge (antigravity" in out
    assert "Drop a loser:" in out
    assert main(["run", "--race", "codex,codex", "x"]) == 2
    assert "different vendors" in capsys.readouterr().err
    assert main(["run", "--race", "codex,claude", "--resume", "1"]) == 2
    assert "cannot be combined with --resume" in capsys.readouterr().err


def test_no_winner_when_every_racer_fails(tmp_path: Path, repo: Path) -> None:
    found, store = _race(tmp_path, repo, codex="stubborn", claude="stubborn")
    with store:
        assert found.status == "failed" and found.winner is None
        assert found.reason == "no racer finished with a change"
        assert "winner" not in store.meta(found.race_id or 0)
        assert store.run_status(found.race_id or 0) == "failed"


def test_a_failed_plan_stops_the_race_before_any_racer(tmp_path: Path, repo: Path) -> None:
    # nobody is left to plan: the planner's replacement would be one of the racers
    found, store = _race(tmp_path, repo, judge="garbage", codex="garbage", claude="garbage")
    with store:
        assert found.status == "failed" and not found.entries
        assert found.notes[0].startswith("no shared plan")
        assert [run.mode for run in store.list_runs()] == ["race:auto"]


def test_a_rejected_plan_stops_the_race_before_any_racer(tmp_path: Path, repo: Path) -> None:
    from orchestra.modes.run import PlanDecision

    providers: dict[str, Provider] = {
        "codex": make(Codex),
        "claude-code": make(ClaudeCode),
        "antigravity": make(Antigravity),
    }
    shown: list[str] = []

    def reject(plan: Any) -> PlanDecision:
        shown.append(plan.summary)
        return PlanDecision("cancel")

    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(settings(tmp_path), providers, store, approve_plan=reject)  # type: ignore[arg-type]
        found = asyncio.run(
            race.run_race(engine, "auto", "make f return 2", repo, RACERS, shuffle=_InOrder())
        )
        assert shown and found.status == "failed" and not found.entries
        assert found.notes[0] == "no shared plan: plan rejected by the user"


def test_race_persists_decision_metadata_and_diff_stat(tmp_path: Path, repo: Path) -> None:
    found, store = _race(tmp_path, repo, judge="judge-b")
    with store:
        race_id = found.race_id or 0
        meta = store.meta(race_id)
        assert meta["reason"] == "agy prefers B"
        assert meta["judge"].startswith("antigravity")
        assert meta["decided_by"] == "judge"
        if "notes" in meta:
            assert isinstance(json.loads(meta["notes"]), list)
        for entry in found.entries:
            assert entry.report is not None and entry.report.run_id is not None
            rmeta = store.meta(entry.report.run_id)
            stat = json.loads(rmeta["diff.stat"])
            assert stat["files"] >= 1
            assert stat["added"] >= 1
            assert stat["removed"] >= 1
    assert race.current_racer() is None


def test_race_persists_excluded_participants(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = RunEngine.run

    async def crash(engine: RunEngine, *args: Any, **kwargs: Any) -> RunReport:
        if kwargs["worker"] == RACERS[0]:
            raise ValueError("racer boom")
        return await run(engine, *args, **kwargs)

    monkeypatch.setattr(RunEngine, "run", crash)
    found, store = _race(tmp_path, repo)
    with store:
        meta = store.meta(found.race_id or 0)
        excluded = json.loads(meta["excluded"])
        assert any("codex" in item["racer"] and "racer boom" in item["reason"] for item in excluded)


def test_current_racer_contextvar_is_set_during_racer(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str | None] = []
    real_run = RunEngine.run

    async def spy(engine: RunEngine, *args: Any, **kwargs: Any) -> RunReport:
        seen.append(race.current_racer())
        return await real_run(engine, *args, **kwargs)

    monkeypatch.setattr(RunEngine, "run", spy)
    found, store = _race(tmp_path, repo)
    store.close()
    assert found.status == "done"
    assert sorted(s for s in seen if s) == ["claude-code", "codex"]
    assert race.current_racer() is None
