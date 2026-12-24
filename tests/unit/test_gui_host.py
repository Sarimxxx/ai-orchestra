"""The window's host: background loop, operations, events and question cards (phase E)."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from typing import Any

import pytest

from orchestra import events
from orchestra.core.errors import OrchestraError
from orchestra.gui.host import (
    Context,
    EventBuffer,
    Host,
    WindowDecider,
    envelope_view,
    question_context,
)
from orchestra.modes.decisions import Confirmation, PlanReview
from orchestra.schemas import Plan, PlanStep

PLAN = Plan(
    summary="change f",
    steps=[PlanStep(title="edit", files=["app.py"], details="return 2")],
    tests=["test_f"],
    risks=["none"],
)


def wait_for(condition: Callable[[], Any], timeout: float = 5.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.01)
    raise AssertionError("condition not met in time")


@pytest.fixture
def cancelled() -> list[int]:
    return []


@pytest.fixture
def host(cancelled: list[int]) -> Iterator[Host]:
    def cancel_runs(run_ids: Iterable[int]) -> None:
        cancelled.extend(run_ids)

    started = Host(cancel_runs)
    started.start()
    yield started
    started.shutdown(timeout=2)


def test_event_buffer_numbers_and_pages() -> None:
    buffer = EventBuffer(limit=3)
    for number in range(5):
        buffer.add({"n": number})
    found, cursor = buffer.since(0)
    assert [item["n"] for item in found] == [2, 3, 4]  # the oldest fell out
    assert cursor == 5
    assert buffer.since(5) == ([], 5)
    first, cursor = buffer.since(0, limit=1)
    assert (first[0]["seq"], cursor) == (3, 3)


def test_envelope_views_cover_every_payload() -> None:
    def view(payload: events.Payload) -> dict[str, Any]:
        return envelope_view(events.Envelope("op1", 1, datetime.now(UTC), payload, 2))

    assert view(events.RunStarted(5, "run:fix"))["kind"] == "run"
    step = view(events.StepChanged(5, 1, "verify", "running", "pytest"))
    assert (step["step"], step["status"], step["text"], step["task"]) == (
        "verify",
        "running",
        "pytest",
        2,
    )
    assert view(events.Line(5, "hello"))["text"] == "hello"
    assert view(events.Activity(5, "codex", "Read app.py"))["who"] == "codex"
    asked = Confirmation(5, "edit", "codex", "/wt", "edit?")
    assert view(events.DecisionAsked(5, "5-1", asked))["kind"] == "asked"
    assert view(events.DecisionClosed(5, "5-1", "yes"))["text"] == "yes"
    assert view(events.RunFinished(5, "done"))["status"] == "done"


def test_a_confirmation_becomes_a_card_and_a_click_answers_it(host: Host) -> None:
    decider = host.decider
    request = Confirmation(7, "commit", "codex", "orchestra/7-x", "Commit?")
    future = host.call_soon(decider.confirm(request))
    question = wait_for(decider.questions)[0]
    assert (question["kind"], question["action"], question["run"]) == ("confirm", "commit", 7)
    assert not decider.answer(question["id"], "maybe")  # not an answer it takes
    assert decider.answer(question["id"], "yes")
    assert future.result(5) is True
    assert decider.questions() == []
    assert not decider.answer(question["id"], "no")  # late click on a closed card


def test_plan_answers(host: Host) -> None:
    decider = host.decider
    for answer, note, action in (
        ("approve", "", "approve"),
        ("revise", "add a test", "revise"),
        ("cancel", "", "cancel"),
    ):
        future = host.call_soon(decider.approve_plan(PlanReview(3, 1, PLAN)))
        question = wait_for(decider.questions)[0]
        assert question["steps"][0]["files"] == ["app.py"]
        assert question["steps"][0]["details"] == "return 2"
        assert question["tests"] == ["test_f"]
        assert decider.answer(question["id"], answer, note)
        decision = future.result(5)
        assert (decision.action, decision.note) == (action, note)
        wait_for(lambda: not decider.questions())


def test_revise_needs_a_note(host: Host) -> None:
    decider = host.decider
    future = host.call_soon(decider.approve_plan(PlanReview(3, 1, PLAN)))
    question = wait_for(decider.questions)[0]
    with pytest.raises(OrchestraError, match="should change"):
        decider.answer(question["id"], "revise", "  ")
    decider.answer(question["id"], "cancel")
    assert future.result(5).action == "cancel"


def test_scoped_decider_flags() -> None:
    decider = WindowDecider()
    assert (decider.confirms, decider.gates_plan, decider.takes_notes) == (True, True, False)
    scoped = decider.scoped(confirms=False, plan_gate=True)
    assert (scoped.confirms, scoped.gates_plan, scoped.takes_notes) == (False, True, False)
    assert asyncio.run(scoped.repair_note(None)) == ""  # type: ignore[arg-type]


def test_a_cancelled_wait_closes_its_card(host: Host) -> None:
    decider = host.decider
    future = host.call_soon(decider.confirm(Confirmation(1, "edit", "codex", "/wt", "edit?")))
    wait_for(decider.questions)
    future.cancel()
    wait_for(lambda: not decider.questions())


def test_an_operation_reports_events_and_its_result(host: Host) -> None:
    async def work(ctx: Context) -> dict[str, Any]:
        publish = events.Operation(ctx.on_event, ctx.operation_id).publish
        publish(events.RunStarted(11, "run:fix"))
        publish(events.Line(11, "working"))
        ctx.activity("codex", "Read app.py")
        return {"ok": True, "type": "run"}

    op_id = host.submit("fix", "fix it", work)
    wait_for(lambda: host.operation(op_id).status != "running")
    state = host.poll(0)
    kinds = [item["kind"] for item in state["events"]]
    assert kinds == ["op", "run", "line", "activity", "op"]
    assert state["events"][-1]["status"] == "done"
    assert state["operations"][0]["runs"] == [11]
    assert "result" not in state["operations"][0]
    assert state["operations"][0]["has_result"] is True
    fetched = host.result(op_id)
    assert fetched["result"] == {"ok": True, "type": "run"}
    assert fetched["status"] == "done"
    assert host.poll(state["cursor"])["events"] == []
    assert not host.cancel(op_id)  # it ended already
    with pytest.raises(OrchestraError, match="no operation"):
        host.result("op99")


def test_question_context_and_emit_helpers(host: Host) -> None:
    decider = host.decider.scoped(confirms=True, plan_gate=False, op_id="op7")

    async def ask() -> bool:
        with question_context(task=2, task_title="fix\x1b[31m login", label="codex"):
            return await decider.confirm(Confirmation(9, "edit", "codex", "/wt", "Edit?"))

    future = host.call_soon(ask())
    question = wait_for(host.decider.questions)[0]
    assert question["op"] == "op7"
    assert question["task"] == 2
    assert question["task_title"] == "fix login"
    assert question["label"] == "codex"
    assert host.decider.answer(question["id"], "yes")
    assert future.result(5) is True

    op_id = host.submit("race", "r", lambda _ctx: asyncio.sleep(0, result={"ok": True}))
    host.emit_line(op_id, "hello \x1b[31mworld")
    host.emit_label(op_id, 42, "codex:gpt")
    wait_for(lambda: host.operation(op_id).status != "running")
    evts = host.poll(0)["events"]
    assert any(e["kind"] == "line" and e["text"] == "hello world" for e in evts)
    assert any(e["kind"] == "label" and e["run"] == 42 and e["text"] == "codex:gpt" for e in evts)


@pytest.mark.parametrize(
    ("result", "error", "status"),
    [
        ({"ok": False}, None, "failed"),
        (None, OrchestraError("no agent"), "error"),
        (None, ValueError("boom"), "error"),
    ],
)
def test_failed_operations(
    host: Host, result: dict[str, Any] | None, error: Exception | None, status: str
) -> None:
    async def work(_ctx: Context) -> dict[str, Any]:
        if error is not None:
            raise error
        assert result is not None
        return result

    op_id = host.submit("ask", "q", work)
    op = wait_for(
        lambda: host.operation(op_id) if host.operation(op_id).status != "running" else None
    )
    assert op.status == status
    if error is not None:
        assert "no agent" in (op.error or "") or "ValueError: boom" in (op.error or "")


def test_cancel_flags_the_runs_of_a_run_operation(host: Host, cancelled: list[int]) -> None:
    release = asyncio.Event()

    async def work(ctx: Context) -> dict[str, Any]:
        publish = events.Operation(ctx.on_event, ctx.operation_id).publish
        publish(events.RunStarted(21, "race:fix"))
        publish(events.RunStarted(22, "run:fix", parent=21))
        await release.wait()
        return {"ok": False}

    op_id = host.submit("fix", "x", work)
    wait_for(lambda: host.operation(op_id).roots)
    assert host.cancel(op_id)
    assert cancelled == [21]  # the root: its children follow it
    host.call_soon(_set(release))
    wait_for(lambda: host.operation(op_id).status != "running")
    assert host.operation(op_id).status == "cancelled"  # failed after a cancel


def test_cancel_stops_an_operation_without_runs_on_the_loop(host: Host) -> None:
    async def work(_ctx: Context) -> dict[str, Any]:
        await asyncio.sleep(60)
        return {}

    op_id = host.submit("ask", "q", work)
    wait_for(lambda: host.operation(op_id).task is not None)
    assert host.cancel(op_id)
    wait_for(lambda: host.operation(op_id).status == "cancelled")


def test_unknown_operation(host: Host) -> None:
    with pytest.raises(OrchestraError, match="no operation"):
        host.cancel("op99")


def test_cancel_before_start(host: Host) -> None:
    started = False

    async def work(_ctx: Context) -> dict[str, Any]:
        nonlocal started
        started = True
        return {"ok": True}

    async def submit_and_cancel() -> str:
        # Stay on the loop until both clicks arrive, before the queued work starts.
        op_id = host.submit("ask", "q", work)
        assert host.cancel(op_id)
        host.cancel(op_id)
        return op_id

    op_id = host.call(submit_and_cancel(), timeout=2)
    wait_for(lambda: host.operation(op_id).status != "running")
    assert host.operation(op_id).status == "cancelled" and not started
    assert not host.cancel(op_id)
    assert [e["status"] for e in host.poll(0)["events"]] == ["running", "cancelled"]


def test_call_timeout_cancels_wait(host: Host) -> None:
    with pytest.raises(TimeoutError):
        host.call(host.decider.approve_plan(PlanReview(3, 1, PLAN)), timeout=0.05)
    host.call(asyncio.sleep(0), timeout=2)
    assert host.decider.questions() == []


def test_a_run_cancelled_elsewhere_is_not_a_failure(host: Host) -> None:
    async def work(_ctx: Context) -> dict[str, Any]:
        return {"ok": False, "type": "run", "status": "cancelled"}

    op_id = host.submit("run", "x", work)
    wait_for(lambda: host.operation(op_id).status != "running")
    assert host.operation(op_id).status == "cancelled"


def test_a_change_that_must_finish_survives_the_timeout(host: Host) -> None:
    done = []

    async def merge() -> None:
        await asyncio.sleep(0.2)
        done.append(True)

    with pytest.raises(TimeoutError):
        host.call(merge(), timeout=0.02, finish=True)
    wait_for(lambda: done)


def test_shutdown_stops_running_work() -> None:
    host = Host(lambda _ids: None)
    host.start()
    host.start()  # a second start is harmless

    async def work(_ctx: Context) -> dict[str, Any]:
        await asyncio.sleep(60)
        return {}

    op_id = host.submit("ask", "q", work)
    wait_for(lambda: host.operation(op_id).task is not None)
    host.shutdown(timeout=2)
    assert host.operation(op_id).status == "cancelled"
    with pytest.raises(OrchestraError, match="not running"):
        host.submit("ask", "q", work)
    host.shutdown()  # twice is harmless


async def _set(event: asyncio.Event) -> None:
    event.set()


def test_one_run_is_resumed_once_at_a_time(host: Host) -> None:
    async def wait(_ctx: Context) -> dict[str, Any]:
        await asyncio.sleep(30)
        return {}

    op = host.submit("resume", "x", wait, resumes=7)
    with pytest.raises(OrchestraError, match="being resumed already"):
        host.submit("resume", "x", wait, resumes=7)
    host.submit("resume", "x", wait, resumes=8)
    host.cancel(op)
    deadline = time.monotonic() + 10
    while host.operation(op).status == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    host.submit("resume", "x", wait, resumes=7)


def test_a_closing_window_lets_a_merge_finish() -> None:
    host = Host(lambda _runs: None)
    host.start()
    done: list[str] = []

    async def merge(_ctx: Context) -> dict[str, Any]:
        async def land() -> None:
            await asyncio.sleep(1.5)
            done.append("landed")

        task = asyncio.create_task(land())
        host.finish_first(task)
        await asyncio.shield(task)
        return {}

    op = host.submit("merge", "x", merge)
    deadline = time.monotonic() + 5
    while host.operation(op).task is None and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.2)
    host.shutdown(0.2)
    assert done == ["landed"]


def test_a_run_that_starts_after_stop_is_stopped() -> None:
    stopped: list[int] = []
    host = Host(stopped.extend)
    host.start()
    go = threading.Event()

    async def work(ctx: Context) -> dict[str, Any]:
        ctx.on_event(events.Envelope("x", 1, datetime.now(UTC), events.RunStarted(1, "run:a")))
        while not go.is_set():
            await asyncio.sleep(0.01)
        assert ctx.stopping()
        ctx.on_event(events.Envelope("x", 2, datetime.now(UTC), events.RunStarted(2, "run:a")))
        return {}

    op = host.submit("batch", "x", work)
    deadline = time.monotonic() + 5
    while not host.operation(op).roots and time.monotonic() < deadline:
        time.sleep(0.01)
    host.cancel(op)
    go.set()
    while host.operation(op).status == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    host.shutdown(1)
    assert stopped[:2] == [1, 2]
