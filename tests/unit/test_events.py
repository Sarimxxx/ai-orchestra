"""Typed events of an operation for a window or an MCP client (A.4 step 5)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from orchestra import events
from orchestra.application import runs as app_runs
from orchestra.core.state import StateStore
from orchestra.modes.decisions import CallbackDecider, Confirmation, PlanDecision, RepairPrompt
from orchestra.modes.run import RunEngine
from orchestra.providers import Antigravity, Codex
from tests.unit.test_run import make, repo, settings

__all__ = ["repo"]  # the fixture


def _engine(tmp_path: Path, store: StateStore, sink: events.Publish, **kwargs: object) -> RunEngine:
    providers = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    return RunEngine(settings(tmp_path), providers, store, on_event=sink, **kwargs)  # type: ignore[arg-type]


def test_a_run_publishes_its_life_in_order(tmp_path: Path, repo: Path) -> None:
    seen: list[events.Payload] = []
    asked: list[str] = []

    def yes(question: str) -> bool:
        asked.append(question)
        return True

    with StateStore(tmp_path / "s.sqlite3") as store:
        report = asyncio.run(
            _engine(tmp_path, store, seen.append, confirm=yes).run("auto", "make f return 2", repo)
        )
    assert report.status == "done", report.steps
    run_id = report.run_id
    assert seen[0] == events.RunStarted(run_id or 0, "run:auto", None)
    assert seen[-1] == events.RunFinished(run_id or 0, "done")
    steps = [(e.kind, e.status) for e in seen if isinstance(e, events.StepChanged)]
    assert steps[:2] == [("plan", "running"), ("plan", "done")]
    assert all(status in ("running", "done") for _, status in steps)
    assert any(isinstance(e, events.Line) and e.text.startswith("[1/") for e in seen)
    questions = [e for e in seen if isinstance(e, events.DecisionAsked)]
    answers = [e for e in seen if isinstance(e, events.DecisionClosed)]
    assert len(questions) == len(answers) == len(asked) >= 3  # edit, verify, commit
    assert [q.request_id for q in questions] == [a.request_id for a in answers]
    assert {a.answer for a in answers} == {"yes"}
    assert all(e.run_id == run_id for e in seen)


def test_a_failing_host_never_breaks_the_run(tmp_path: Path, repo: Path) -> None:
    def broken(_payload: events.Payload) -> None:
        raise RuntimeError("the window crashed")

    with StateStore(tmp_path / "s.sqlite3") as store:
        report = asyncio.run(_engine(tmp_path, store, broken).run("auto", "make f return 2", repo))
    assert report.status == "done", report.steps


def test_parent_runs_are_announced(tmp_path: Path) -> None:
    seen: list[events.Payload] = []
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = _engine(tmp_path, store, seen.append)
        parent = engine.open_run("race:fix")
        child = engine.open_run("run:fix", parent=parent)
        engine.finish(parent, "failed")
        assert store.run_status(parent) == "failed"
    assert seen == [
        events.RunStarted(parent, "race:fix"),
        events.RunStarted(child, "run:fix", parent),
        events.RunFinished(parent, "failed"),
    ]


def test_envelopes_are_numbered_without_gaps_and_tagged_by_task() -> None:
    got: list[events.Envelope] = []
    operation = events.Operation(got.append, "op-1")
    operation.publish(events.Line(1, "a"))
    with events.in_task(2):
        operation.publish(events.Line(1, "b"))
    operation.publish(events.RunFinished(1, "done"))
    assert [(e.seq, e.task_index, e.kind) for e in got] == [
        (1, None, "Line"),
        (2, 2, "Line"),
        (3, None, "RunFinished"),
    ]
    assert {e.operation_id for e in got} == {"op-1"}
    assert events.Operation(got.append).id != events.Operation(got.append).id


def test_hooks_publish_only_when_a_host_listens() -> None:
    assert app_runs.Hooks().publisher() is events.no_events
    got: list[events.Envelope] = []
    publish = app_runs.Hooks(on_event=got.append, operation_id="x").publisher()
    publish(events.Line(7, "hi"))
    assert got[0].operation_id == "x" and got[0].payload == events.Line(7, "hi")


def test_an_ended_wait_is_closed_as_cancelled() -> None:
    seen: list[events.Payload] = []

    async def scenario() -> None:
        gate = asyncio.Event()

        class Slow:
            confirms = gates_plan = takes_notes = True

            async def confirm(self, _request: Confirmation) -> bool:
                await gate.wait()
                return True

        observed = events.ObservedDecider.around(Slow(), seen.append)  # type: ignore[arg-type]
        waiting = asyncio.create_task(observed.confirm(Confirmation(5, "commit", "c", "b", "?")))
        await asyncio.sleep(0.01)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting

    asyncio.run(scenario())
    assert [type(e).__name__ for e in seen] == ["DecisionAsked", "DecisionClosed"]
    closed = seen[1]
    assert isinstance(closed, events.DecisionClosed) and closed.answer == "cancelled"


def test_plan_and_note_answers_are_published() -> None:
    seen: list[events.Payload] = []
    inner = CallbackDecider(None, lambda _plan: PlanDecision("revise", "x"), lambda _r, _l: "note")
    observed = events.ObservedDecider.around(inner, seen.append)
    assert asyncio.run(observed.repair_note(RepairPrompt(3, 1, 2))) == "note"
    closed = [e for e in seen if isinstance(e, events.DecisionClosed)]
    assert closed[0].answer == "note" and closed[0].request_id == "3-1"
