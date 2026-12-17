"""The application layer: the calls the CLI, the window and the MCP server share."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from orchestra import batch
from orchestra.application import runs as app_runs
from orchestra.application.projects import Project
from orchestra.core.config import Settings
from orchestra.core.env import DEPTH_VAR
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes.run import PlanDecision
from orchestra.roles import parse_roles


def test_project_reads_its_own_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".orchestra.toml").write_text('[routing]\nstrategy = "quality"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path.parent)  # the process directory must not matter
    project = Project.at(tmp_path)
    assert project.root == tmp_path.resolve()
    assert project.settings().routing.strategy == "quality"
    assert project.load({"routing": {"strategy": "speed"}}).sources["routing.strategy"] == "flag"


def test_project_defaults_to_the_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert Project.at(None, profile="p").root == tmp_path.resolve()


def test_every_operation_refuses_a_nested_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(DEPTH_VAR, "1")
    settings = Settings()
    racers = parse_roles("claude,codex")
    calls = [
        app_runs.run(settings, "fix", "task", tmp_path),
        app_runs.resume(settings, 1),
        app_runs.run_race(settings, "fix", "task", tmp_path, racers),
        app_runs.run_escalation(settings, "fix", "task", tmp_path),
        app_runs.run_batch(settings, [batch.BatchTask("task")], "fix", tmp_path),
    ]
    for call in calls:
        with pytest.raises(OrchestraError, match="nested runs are refused"):
            asyncio.run(call)


def test_an_empty_task_is_refused(tmp_path: Path) -> None:
    with pytest.raises(OrchestraError, match="empty task"):
        asyncio.run(app_runs.run(Settings(), "fix", "  \n", tmp_path))


def test_an_unknown_batch_mode_fails_before_anything_starts(tmp_path: Path) -> None:
    tasks = [batch.BatchTask("a"), batch.BatchTask("b", mode="no-such-mode")]
    with pytest.raises(OrchestraError, match="no-such-mode"):
        asyncio.run(app_runs.run_batch(Settings(), tasks, "fix", tmp_path))


def test_the_plan_gate_needs_a_planning_mode(tmp_path: Path) -> None:
    hooks = app_runs.Hooks(approve_plan=lambda _plan: PlanDecision("approve"))
    with pytest.raises(OrchestraError, match="needs a mode with a plan step"):
        asyncio.run(app_runs.run(Settings(), "fix", "task", tmp_path, hooks=hooks))


def test_racers_get_no_repair_note_and_only_one_run_confirms(tmp_path: Path) -> None:
    def note(_round: int, _limit: int) -> str:
        return "note"

    def yes(_question: str) -> bool:
        return True

    hooks = app_runs.Hooks(confirm=yes, repair_note=note)
    with StateStore(tmp_path / "state.db") as store:
        racer = app_runs._engine(Settings(), store, hooks, None, notes=False)
        single = app_runs._engine(Settings(), store, hooks, None, confirm=True)
    assert racer.repair_note is None and racer.confirm is None
    assert single.repair_note is note and single.confirm is yes
