"""An agent that fails does not end the run: one more try, then another agent (step 17.1)."""

from __future__ import annotations

import asyncio
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra.core.config import ClaudeCodeSettings, ProviderSettings, Settings
from orchestra.core.errors import NoAgentError
from orchestra.core.models import ProviderName
from orchestra.core.state import StateStore
from orchestra.modes.council import run_council
from orchestra.modes.pipelines import get_mode
from orchestra.modes.run import RunEngine, RunReport
from orchestra.providers import Antigravity, ClaudeCode, Codex, Provider
from orchestra.roles import RoleSpec
from tests.unit.test_run import CHECK, git, repo

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

__all__ = ["repo"]  # the fixture

SEQUENCE = Path(__file__).resolve().parent.parent / "helpers" / "sequence_cli.py"
KINDS: dict[ProviderName, tuple[type[Provider], str]] = {
    "codex": (Codex, "codex"),
    "antigravity": (Antigravity, "agy"),
    "claude-code": (ClaudeCode, "claude"),
}


def agents(tmp_path: Path, timeout_s: float = 60, **scenarios: str) -> dict[ProviderName, Provider]:
    """``codex="quota,solve"``: what the first call does, and every later one."""
    names: dict[str, ProviderName] = {
        "codex": "codex",
        "agy": "antigravity",
        "claude": "claude-code",
    }
    found: dict[ProviderName, Provider] = {}
    for short, scenario in scenarios.items():
        kind, binary = KINDS[names[short]]
        section = ClaudeCodeSettings if kind is ClaudeCode else ProviderSettings
        argv = (sys.executable, str(SEQUENCE), str(tmp_path / f"{short}.calls"), binary, scenario)
        found[names[short]] = kind(section(executable=argv, timeout_s=timeout_s))
    return found


def settings(tmp_path: Path, **verify: Any) -> Settings:
    return Settings.model_validate(
        {
            "state_dir": str(tmp_path / "state"),
            "roles": {"worker": "codex", "critic": "claude", "planner": "agy", "scout": "agy"},
            "verify": {"commands": [CHECK], "max_fixes": 1, **verify},
            # Claude's own reserve would rule it out: the fakes report half a window used
            "routing": {"claude_reserve": 0.0},
        }
    )


def run(
    tmp_path: Path,
    repo: Path,
    providers: dict[ProviderName, Provider],
    mode: str = "auto",
    *,
    handoff: bool | None = None,
    config: Settings | None = None,
) -> tuple[RunReport, list[tuple[str, str, str]]]:
    """The report, and every agent call as (role, provider, outcome)."""
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(config or settings(tmp_path), providers, store)
        report = asyncio.run(engine.run(mode, "make f return 2", repo, handoff=handoff))
        calls = [(a.role, a.provider, a.outcome) for a in store.attempts(report.run_id or 0)]
        meta = store.meta(report.run_id or 0)
        for name in ("planner", "worker", "critic", "scout"):
            if name in report.roles:
                assert meta[f"role.{name}"] == report.roles[name], "--resume must know"
    return report, calls


def test_a_limit_in_the_plan_does_not_end_the_run(tmp_path: Path, repo: Path) -> None:
    providers = agents(tmp_path, codex="solve", agy="quota", claude="ok")
    report, calls = run(tmp_path, repo, providers)
    assert report.status == "done", report.steps
    assert report.proof == "tests+review"
    assert calls[0] == ("planner", "antigravity", "quota")
    assert calls[1][0] == "planner" and calls[1][2] == "success"
    assert calls[1][1] != "antigravity", "a spent limit is not worth a second try"
    assert report.roles["planner"].startswith(calls[1][1])
    assert any("antigravity" in note and "quota" in note for note in report.notes)
    assert [role for role, *_ in calls].count("critic") == 1


def test_a_passing_error_gets_one_more_try(tmp_path: Path, repo: Path) -> None:
    report, calls = run(
        tmp_path, repo, agents(tmp_path, codex="solve", agy="garbage,ok", claude="ok")
    )
    assert report.status == "done", report.steps
    assert [(role, who) for role, who, _ in calls[:2]] == [("planner", "antigravity")] * 2
    assert report.roles["planner"].startswith("antigravity")


def test_an_error_that_stays_goes_to_another_agent(tmp_path: Path, repo: Path) -> None:
    report, calls = run(tmp_path, repo, agents(tmp_path, codex="solve", agy="garbage", claude="ok"))
    assert report.status == "done", report.steps
    planners = [who for role, who, _ in calls if role == "planner"]
    assert planners[:2] == ["antigravity"] * 2 and len(planners) == 3
    assert planners[2] != "antigravity"


def test_a_hanging_agent_is_replaced_without_a_second_wait(tmp_path: Path, repo: Path) -> None:
    providers = agents(tmp_path, codex="solve", claude="ok")
    providers |= agents(tmp_path, timeout_s=2, agy="hang")
    report, calls = run(tmp_path, repo, providers)
    assert report.status == "done", report.steps
    assert [who for role, who, _ in calls if role == "planner"].count("antigravity") == 1


def test_a_missing_program_is_replaced(tmp_path: Path, repo: Path) -> None:
    # Claude's quota is not asked for beforehand, so the router cannot know
    base = settings(tmp_path)
    roles = base.roles.model_copy(update={"planner": "claude", "critic": "agy"})
    providers = agents(tmp_path, codex="solve", agy="ok")
    gone = ClaudeCodeSettings(executable=(str(tmp_path / "gone.exe"),))
    providers["claude-code"] = ClaudeCode(gone)
    config = base.model_copy(update={"roles": roles})
    report, _calls = run(tmp_path, repo, providers, config=config)
    assert report.status == "done", report.steps
    assert any("gone.exe" in note for note in report.notes)


def test_the_reason_for_a_closed_pool_names_the_missing_program(tmp_path: Path, repo: Path) -> None:
    providers = agents(tmp_path, codex="solve", claude="ok")
    providers["antigravity"] = Antigravity(ProviderSettings(executable=(str(tmp_path / "no.exe"),)))
    with pytest.raises(NoAgentError, match=r"no\.exe") as found:
        run(tmp_path, repo, providers)
    assert "after the reset" not in str(found.value), "waiting does not help"


def test_a_limit_at_the_first_edit_brings_another_worker(tmp_path: Path, repo: Path) -> None:
    providers = agents(tmp_path, codex="half", agy="ok,solve", claude="ok")
    report, calls = run(tmp_path, repo, providers)
    assert report.status == "done", report.steps
    workers = [who for role, who, _ in calls if role == "worker"]
    assert workers == ["codex", "antigravity"], "not the critic's vendor while there is another"
    assert report.roles["critic"].startswith("claude-code")
    assert report.proof == "tests+review"
    log = (Path(report.worktree or "") / "prompts.log").read_text(encoding="utf-8")
    assert "stopped in the middle" in log, "the new worker must know about half-done edits"
    body = git(repo, "log", "-1", "--format=%b", report.branch or "")
    assert "worker antigravity" in body and "codex" in body, "its edits may be in the commit"


def test_the_critic_never_shares_the_new_workers_vendor(tmp_path: Path, repo: Path) -> None:
    config = settings(tmp_path)
    tiers = {"standard": ("codex", "claude-code"), "deep": ("claude-code", "antigravity")}
    routing = config.routing.model_copy(
        update={
            "tiers": config.routing.tiers.model_copy(update=tiers),
            "role_tiers": config.routing.role_tiers.model_copy(update={"critic": "deep"}),
        }
    )
    config = config.model_copy(update={"routing": routing})
    providers = agents(tmp_path, codex="quota", agy="ok", claude="solve")
    report, calls = run(tmp_path, repo, providers, config=config)
    assert report.status == "done", report.steps
    assert report.roles["worker"].startswith("claude-code")
    assert report.roles["critic"].startswith("antigravity")
    assert [who for role, who, _ in calls if role == "critic"] == ["antigravity"]


def test_no_new_worker_that_nobody_could_review(tmp_path: Path, repo: Path) -> None:
    config = settings(tmp_path).model_copy(
        update={"roles": settings(tmp_path).roles.model_copy(update={"critic": "agy"})}
    )
    report, calls = run(tmp_path, repo, agents(tmp_path, codex="quota", agy="ok"), config=config)
    assert report.status == "failed"
    assert [who for role, who, _ in calls if role == "worker"] == ["codex"]
    assert report.roles["critic"].startswith("antigravity"), "the critic stays"
    assert any("no critic of another vendor" in note for note in report.notes)


def test_a_racer_keeps_its_worker(tmp_path: Path, repo: Path) -> None:
    # a race and the ladder change the worker themselves
    providers = agents(tmp_path, codex="quota", agy="ok", claude="ok")
    report, calls = run(tmp_path, repo, providers, handoff=False)
    assert report.status == "failed"
    assert [who for role, who, _ in calls if role == "worker"] == ["codex"]


def test_both_agents_fail(tmp_path: Path, repo: Path) -> None:
    providers = agents(tmp_path, codex="quota", agy="quota", claude="quota")
    report, calls = run(tmp_path, repo, providers)
    assert report.status == "failed"
    assert len(calls) == 2, "one replacement, not a tour through every subscription"
    assert "limit" in report.steps[-1].detail


def test_a_worker_that_only_talks_is_replaced(tmp_path: Path, repo: Path) -> None:
    providers = agents(tmp_path, codex="lazy", agy="ok,solve", claude="ok")
    report, calls = run(tmp_path, repo, providers)
    assert report.status == "done", report.steps
    assert [who for role, who, _ in calls if role == "worker"] == ["codex", "codex", "antigravity"]


def test_a_yes_is_for_one_worker(tmp_path: Path, repo: Path) -> None:
    asked: list[str] = []

    def confirm(question: str) -> bool:
        asked.append(question)
        return "antigravity" not in question

    providers = agents(tmp_path, codex="quota", agy="ok,solve", claude="ok")
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(settings(tmp_path), providers, store, confirm=confirm)
        report = asyncio.run(engine.run("auto", "make f return 2", repo))
        workers = [a.provider for a in store.attempts(report.run_id or 0) if a.role == "worker"]
    assert report.status == "failed" and "not confirmed" in report.steps[-1].detail
    assert workers == ["codex"]
    assert "Let codex" in asked[0] and "Let antigravity" in asked[1]


def test_the_scout_and_the_shared_plan_of_a_race(tmp_path: Path, repo: Path) -> None:
    providers = agents(tmp_path, codex="ok", agy="quota", claude="ok")
    report, _calls = run(tmp_path, repo, providers, "research")
    assert report.status == "done" and report.research is not None
    config = settings(tmp_path)
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(config, providers, store)
        race = engine.open_run("race:auto")
        plan, _ = asyncio.run(
            engine.plan_only(race, get_mode(config, "auto"), "t", repo, RoleSpec("antigravity"))
        )
    assert plan is not None


# ----------------------------------------------------------------------- council
def ask_council(
    tmp_path: Path, providers: dict[ProviderName, Provider], reserves: list[RoleSpec]
) -> Any:
    members = [RoleSpec("codex"), RoleSpec("antigravity")]
    return asyncio.run(
        run_council(
            providers, "q", tmp_path, members=members, reserves=reserves, synthesizer=members[0]
        )
    )


def test_the_next_agent_takes_the_place_of_a_council_member(tmp_path: Path) -> None:
    providers = agents(tmp_path, codex="ok", agy="quota", claude="ok")
    council = ask_council(tmp_path, providers, [RoleSpec("claude-code")])
    assert [str(m.role) for m in council.answered] == ["codex", "claude-code"]
    assert council.synthesis is not None
    assert [(str(m.role), m.result.error) for m in council.members if m.answer is None] == [
        ("antigravity", "quota")
    ], "the failure stays visible"
    assert len({m.label for m in council.members}) == 3


def test_a_council_without_reserves_goes_on_as_before(tmp_path: Path) -> None:
    providers = agents(tmp_path, codex="ok", agy="quota")
    council = ask_council(tmp_path, providers, [])
    assert len(council.members) == 2 and len(council.answered) == 1
    assert "fewer than two" in (council.synthesis_error or "")
