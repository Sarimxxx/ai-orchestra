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
from orchestra.routing.router import Router


def _fake_router(settings: Settings, *, available: set[str] | None = None) -> Router:
    return Router(
        settings,
        {},
        available=available or {"codex", "claude-code", "antigravity"},
    )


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


def test_callbacks_become_a_decider(tmp_path: Path) -> None:
    def note(_round: int, _limit: int) -> str:
        return "note"

    def yes(_question: str) -> bool:
        return True

    hooks = app_runs.Hooks(confirm=yes, repair_note=note)
    with StateStore(tmp_path / "state.db") as store:
        engine = app_runs._engine(Settings(), store, hooks, hooks.deciding(), None)
    assert engine.decider.confirms and engine.decider.takes_notes
    assert not engine.decider.gates_plan


def test_estimate_race_escalation_and_batch_call_no_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings()
    called: list[str] = []

    async def make_router(*args: object, **kwargs: object) -> Router:
        return _fake_router(settings)

    def boom(_settings: Settings) -> dict[str, object]:
        class _Never:
            async def run(self, *_a: object, **_kw: object) -> None:
                called.append("run")
                raise AssertionError("estimate must never invoke an agent")

        return {"codex": _Never(), "claude-code": _Never(), "antigravity": _Never()}

    monkeypatch.setattr(app_runs.autoroute, "make_router", make_router)
    monkeypatch.setattr(app_runs.service, "build_providers", boom)

    racers = parse_roles("codex,claude")
    race_est = asyncio.run(app_runs.estimate_race(settings, "auto", racers))
    assert race_est.title == "race auto"
    labels = [line.call.label for line in race_est.lines]
    assert "planner" in labels
    assert "judge" in labels
    assert any(label.startswith("racer 1") for label in labels)
    assert any(label.startswith("racer 2") for label in labels)

    esc_est = asyncio.run(app_runs.estimate_escalation(settings, "auto", start="standard"))
    assert esc_est.title == "escalate auto"
    esc_labels = [line.call.label for line in esc_est.lines]
    assert "planner" in esc_labels
    assert any(label.startswith("standard") for label in esc_labels)
    assert any(label.startswith("deep") for label in esc_labels)
    assert not any(label.startswith("quick") for label in esc_labels)

    tasks = [batch.BatchTask("one"), batch.BatchTask("two", mode="fix")]
    batch_est = asyncio.run(app_runs.estimate_batch(settings, tasks, "auto", parallel=2))
    assert batch_est.title == "batch (2 tasks)"
    assert any("parallel" in note for note in batch_est.notes)
    assert any(line.call.label.startswith("#1 ") for line in batch_est.lines)
    assert any(line.call.label.startswith("#2 ") for line in batch_est.lines)
    assert called == []


def test_estimate_validation_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings()

    async def make_router(*args: object, **kwargs: object) -> Router:
        return _fake_router(settings)

    monkeypatch.setattr(app_runs.autoroute, "make_router", make_router)
    monkeypatch.setattr(app_runs.service, "build_providers", lambda _s: {})

    with pytest.raises(OrchestraError, match="different vendors"):
        asyncio.run(app_runs.estimate_race(settings, "auto", parse_roles("codex,codex")))
    with pytest.raises(OrchestraError, match="nothing to race"):
        asyncio.run(app_runs.estimate_race(settings, "plan", parse_roles("codex,claude")))
    with pytest.raises(OrchestraError, match="quick or standard"):
        asyncio.run(app_runs.estimate_escalation(settings, "auto", start="deep"))
    with pytest.raises(OrchestraError, match="nothing to escalate"):
        asyncio.run(app_runs.estimate_escalation(settings, "research", start="quick"))
    with pytest.raises(OrchestraError, match="empty"):
        asyncio.run(app_runs.estimate_batch(settings, [], "fix"))
    with pytest.raises(OrchestraError, match="parallel"):
        asyncio.run(app_runs.estimate_batch(settings, [batch.BatchTask("x")], "fix", parallel=9))
    with pytest.raises(OrchestraError, match="no-such-mode"):
        asyncio.run(
            app_runs.estimate_batch(settings, [batch.BatchTask("x", mode="no-such-mode")], "fix")
        )


def test_parse_batch_text_lines_and_blocks() -> None:
    modes = ("auto", "fix", "docs")
    assert app_runs.parse_batch_text("  \n# only comment\n", modes=modes) == []

    lines = "# header\nfix: repair login\nadd footer\n\n"
    assert app_runs.parse_batch_text(lines, modes=modes) == [
        batch.BatchTask("repair login", "fix"),
        batch.BatchTask("add footer", None),
    ]

    blocks = (
        "# comment above\n"
        "fix: repair login\n"
        "# ignore inside block\n"
        "when password has spaces\n"
        "\n"
        "   \n"
        "docs: update readme\n"
        "with examples\n"
    )
    assert app_runs.parse_batch_text(blocks, modes=modes) == [
        batch.BatchTask("repair login\nwhen password has spaces", "fix"),
        batch.BatchTask("update readme\nwith examples", "docs"),
    ]


def test_can_resume_rules(tmp_path: Path) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    with StateStore(tmp_path / "state.db") as store:

        def make_run(
            mode: str,
            status: str,
            *,
            meta_mode: str | None = "fix",
            worktree: Path | None = None,
            parent: int | None = None,
            merged: str | None = None,
        ) -> int:
            rid = store.start_run(mode)
            if meta_mode is not None:
                store.set_meta(rid, "mode", meta_mode)
            if worktree is not None:
                store.set_meta(rid, "worktree", str(worktree))
            if parent is not None:
                store.set_meta(rid, "parent", str(parent))
            if merged is not None:
                store.set_meta(rid, "merged", merged)
            if status != "running":
                store.finish_run(rid, status)
            return rid

        assert app_runs.can_resume(store, make_run("run:fix", "failed", worktree=wt)) is True
        assert app_runs.can_resume(store, make_run("run:fix", "cancelled", worktree=wt)) is True
        assert app_runs.can_resume(store, make_run("run:fix", "parked")) is True
        assert app_runs.can_resume(store, make_run("run:fix", "done", worktree=wt)) is False
        assert app_runs.can_resume(store, make_run("run:fix", "running", worktree=wt)) is False
        assert app_runs.can_resume(store, make_run("run:fix", "dry-run")) is False
        assert app_runs.can_resume(store, make_run("run:fix", "failed", meta_mode=None)) is False
        assert (
            app_runs.can_resume(store, make_run("run:fix", "failed", worktree=tmp_path / "gone"))
            is False
        )
        assert app_runs.can_resume(store, make_run("ask", "failed")) is False
        assert app_runs.can_resume(store, make_run("race:auto", "failed")) is False
        assert app_runs.can_resume(store, make_run("escalate:auto", "failed")) is False

        # Running parent blocks resuming child
        running_race = make_run("race:auto", "running", meta_mode="auto")
        child_of_running = make_run("run:auto", "failed", meta_mode="auto", parent=running_race)
        assert app_runs.can_resume(store, child_of_running) is False

        # Finished unmerged race allows resuming failed racer
        done_race = make_run("race:auto", "done", meta_mode="auto")
        stopped_racer = make_run("run:auto", "failed", meta_mode="auto", parent=done_race)
        store.set_meta(stopped_racer, "race", str(done_race))
        make_run("run:auto", "done", meta_mode="auto", parent=done_race)
        assert app_runs.can_resume(store, stopped_racer) is True

        # Once any participant in a race is merged, no sibling may be resumed
        merged_race = make_run("race:auto", "done", meta_mode="auto")
        r1 = make_run("run:auto", "done", meta_mode="auto", parent=merged_race, merged="main@abc")
        r2 = make_run("run:auto", "failed", meta_mode="auto", parent=merged_race)
        assert r1 != r2
        assert app_runs.can_resume(store, r2) is False

        # Finished unmerged escalation allows resuming stopped rung
        done_esc = make_run("escalate:auto", "failed", meta_mode="auto")
        rung = make_run("run:auto", "failed", meta_mode="auto", parent=done_esc)
        assert app_runs.can_resume(store, rung) is True

        with pytest.raises(KeyError):
            app_runs.can_resume(store, 99999)
