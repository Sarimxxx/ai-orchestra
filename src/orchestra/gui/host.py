"""The window's engine room: a background asyncio loop, operations, events, questions.

pywebview calls the bridge on a new thread per call, so nothing here may block the
caller for long: an operation is started on the loop and its id comes back at once.
The page then asks :meth:`Host.poll` a few times a second for new events, open
questions and operation states (pull, not push: no ``evaluate_js`` from other threads,
and a page that missed a poll loses nothing).

Every text that reaches the page is plain data; the page shows it with
``textContent`` only (agents wrote some of it).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import itertools
import logging
import threading
from collections import deque
from collections.abc import Awaitable, Callable, Generator, Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from orchestra import events
from orchestra.core.errors import OrchestraError
from orchestra.core.terminal import block
from orchestra.modes.decisions import (
    Confirmation,
    Decider,
    PlanDecision,
    PlanReview,
    RepairPrompt,
)

log = logging.getLogger(__name__)

Json = dict[str, Any]
#: Optional metadata (op id, batch task, label) attached to question cards in this task.
_question_ctx: ContextVar[Json | None] = ContextVar("orchestra_question_ctx", default=None)


@contextlib.contextmanager
def question_context(**fields: Any) -> Generator[None]:
    """Tag any decision card opened inside this context with extra plain metadata."""
    cleaned: Json = {
        key: block(value) if isinstance(value, str) else value for key, value in fields.items()
    }
    outer = _question_ctx.get()
    merged = {**(outer or {}), **cleaned}
    token = _question_ctx.set(merged)
    try:
        yield
    finally:
        _question_ctx.reset(token)


#: The most events the host keeps; a page that falls further behind reloads its view.
EVENT_LIMIT = 5000
#: The most events one poll returns.
POLL_LIMIT = 500
#: How long a closed window waits for a merge that is moving the branch (seconds).
FINISH_S = 60.0


class EventBuffer:
    """Events for the page, numbered 1, 2, 3 … across all operations (thread-safe)."""

    def __init__(self, limit: int = EVENT_LIMIT) -> None:
        self._items: deque[Json] = deque(maxlen=limit)
        self._seq = itertools.count(1)
        self._lock = threading.Lock()

    def add(self, item: Json) -> int:
        with self._lock:
            seq = next(self._seq)
            self._items.append({**item, "seq": seq})
            return seq

    def since(self, after: int, limit: int = POLL_LIMIT) -> tuple[list[Json], int]:
        """Events after ``after`` (at most ``limit``) and the cursor for the next call."""
        with self._lock:
            found = [item for item in self._items if item["seq"] > after][: max(1, limit)]
        return found, (found[-1]["seq"] if found else after)


# ------------------------------------------------------------------------ questions
QuestionKind = Literal["confirm", "plan", "merge"]


@dataclass(slots=True)
class _Question:
    id: str
    kind: QuestionKind
    view: Json
    future: asyncio.Future[tuple[str, str]]


class WindowDecider:
    """Questions of the engine become cards in the window; a click answers them.

    Each open question has its own id, so a late click on a card that was already
    answered, or whose run was cancelled meanwhile, is refused instead of answering
    the next question. Use :meth:`scoped` to choose which points a run asks."""

    def __init__(self, on_change: Callable[[], None] | None = None) -> None:
        self._open: dict[str, _Question] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._on_change = on_change or (lambda: None)

    # The flags of the full window decider; :meth:`scoped` narrows them per run.
    @property
    def confirms(self) -> bool:
        return True

    @property
    def gates_plan(self) -> bool:
        return True

    @property
    def takes_notes(self) -> bool:
        return False

    def scoped(self, *, confirms: bool, plan_gate: bool, op_id: str | None = None) -> Decider:
        return _Scoped(self, confirms=confirms, plan_gate=plan_gate, op_id=op_id)

    async def _ask(self, kind: QuestionKind, view: Json) -> tuple[str, str]:
        loop = asyncio.get_running_loop()
        extra = _question_ctx.get()
        payload = {**(extra or {}), **view}
        with self._lock:
            question = _Question(f"q{next(self._ids)}", kind, payload, loop.create_future())
            self._open[question.id] = question
        self._on_change()
        try:
            return await question.future
        finally:
            with self._lock:
                self._open.pop(question.id, None)
            self._on_change()

    async def confirm(self, request: Confirmation) -> bool:
        answer, _ = await self._ask(
            "confirm",
            {
                "run": request.run_id,
                "action": request.action,
                "role": request.role,
                "target": request.target,
                "question": request.question,
            },
        )
        return answer == "yes"

    async def approve_plan(self, request: PlanReview) -> PlanDecision:
        plan = request.plan
        answer, note = await self._ask(
            "plan",
            {
                "run": request.run_id,
                "revision": request.revision,
                "summary": plan.summary,
                "steps": [step.model_dump(mode="json") for step in plan.steps],
                "tests": list(plan.tests),
                "risks": list(plan.risks),
            },
        )
        if answer == "revise":
            return PlanDecision("revise", note)
        return PlanDecision("approve" if answer == "approve" else "cancel")

    async def repair_note(self, request: RepairPrompt) -> str:
        return ""

    async def confirm_merge(self, view: Json) -> bool:
        """Whether to move the person's branch to what the merge queue checked."""
        answer, _ = await self._ask("merge", view)
        return answer == "yes"

    def questions(self) -> list[Json]:
        with self._lock:
            return [{"id": q.id, "kind": q.kind, **q.view} for q in self._open.values()]

    def answer(self, question_id: str, answer: str, note: str = "") -> bool:
        """Answer an open question from any thread. ``False``: no such open question
        (answered already, or its run ended) or an answer it does not take."""
        with self._lock:
            question = self._open.get(question_id)
        if question is None:
            return False
        yes_no = {"yes", "no"}
        allowed = {
            "confirm": yes_no,
            "merge": yes_no,
            "plan": {"approve", "revise", "cancel"},
        }
        if answer not in allowed[question.kind]:
            return False
        if answer == "revise" and not note.strip():
            raise OrchestraError("say what the planner should change")
        with self._lock:  # the first click wins, even before the loop delivers it
            if self._open.pop(question_id, None) is None:
                return False
        self._on_change()
        future = question.future

        def deliver() -> None:
            if not future.done():
                future.set_result((answer, note.strip()))

        try:
            future.get_loop().call_soon_threadsafe(deliver)
        except RuntimeError:  # the loop is closed: nobody waits any more
            return False
        return True


@dataclass(frozen=True, slots=True)
class _Scoped:
    inner: WindowDecider
    confirms: bool
    plan_gate: bool
    op_id: str | None = None

    @property
    def gates_plan(self) -> bool:
        return self.plan_gate

    @property
    def takes_notes(self) -> bool:
        return False

    async def confirm(self, request: Confirmation) -> bool:
        if self.op_id is not None:
            with question_context(op=self.op_id):
                return await self.inner.confirm(request)
        return await self.inner.confirm(request)

    async def approve_plan(self, request: PlanReview) -> PlanDecision:
        if self.op_id is not None:
            with question_context(op=self.op_id):
                return await self.inner.approve_plan(request)
        return await self.inner.approve_plan(request)

    async def repair_note(self, request: RepairPrompt) -> str:
        return ""


# ----------------------------------------------------------------------- operations
OperationStatus = Literal["running", "done", "failed", "cancelled", "error"]


@dataclass(slots=True)
class Operation:
    id: str
    kind: str
    title: str
    started_at: datetime
    status: OperationStatus = "running"
    #: Top-level runs it started (a race's or a ladder's children are not listed).
    roots: list[int] = field(default_factory=list)
    runs: list[int] = field(default_factory=list)
    result: Json | None = None
    error: str | None = None
    cancel_asked: bool = False
    #: The run it continues: only one operation at a time may do that.
    resumes: int | None = None
    task: asyncio.Task[Json] | None = None

    def view(self) -> Json:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "started_at": self.started_at.isoformat(),
            "status": self.status,
            "runs": list(self.runs),
            "has_result": self.result is not None,
            "error": self.error,
            "cancel_asked": self.cancel_asked,
        }


@dataclass(frozen=True, slots=True)
class Context:
    """What an operation gets: its id, a sink for typed events and a progress sink."""

    operation_id: str
    on_event: Callable[[events.Envelope], None]
    activity: Callable[[str, str], None]
    #: Whether the person clicked Stop.
    stopping: Callable[[], bool] = lambda: False


#: Turns a finished operation's report into a plain dict for the page.
Work = Callable[[Context], Awaitable[Json]]
#: Asks the runs of a cancelled operation to stop (the shared state's cancel flag).
CancelRuns = Callable[[Iterable[int]], None]


def envelope_view(envelope: events.Envelope) -> Json:
    payload = envelope.payload
    item: Json = {"op": envelope.operation_id, "task": envelope.task_index}
    match payload:
        case events.RunStarted(run_id, mode, parent):
            item |= {"kind": "run", "run": run_id, "mode": mode, "parent": parent}
        case events.StepChanged(run_id, index, kind, status, detail):
            item |= {
                "kind": "step",
                "run": run_id,
                "index": index,
                "step": kind,
                "status": status,
                "text": detail,
            }
        case events.Line(run_id, text):
            item |= {"kind": "line", "run": run_id, "text": text}
        case events.Activity(run_id, who, text):
            item |= {"kind": "activity", "run": run_id, "who": who, "text": text}
        case events.DecisionAsked(run_id, _, _):
            item |= {"kind": "asked", "run": run_id}
        case events.DecisionClosed(run_id, _, answer):
            item |= {"kind": "answered", "run": run_id, "text": answer}
        case events.RunFinished(run_id, status):
            item |= {"kind": "finished", "run": run_id, "status": status}
    return item


class Host:
    """Owns the background loop and every operation the window started."""

    def __init__(self, cancel_runs: CancelRuns) -> None:
        self.events = EventBuffer()
        self.decider = WindowDecider()
        self._cancel_runs = cancel_runs
        self._ops: dict[str, Operation] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        #: Work that a closed window must not break off: half a merge.
        self._finishing: set[asyncio.Task[Any]] = set()

    def finish_first(self, task: asyncio.Task[Any]) -> None:
        """Let ``task`` come to its end even if the window closes."""
        self._finishing.add(task)
        task.add_done_callback(self._finishing.discard)

    # ---------------------------------------------------------------- the loop
    def start(self) -> None:
        if self._thread is not None:
            return
        ready = threading.Event()

        def serve() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            ready.set()
            try:
                loop.run_forever()
            finally:
                loop.run_until_complete(loop.shutdown_asyncgens())
                loop.close()

        self._thread = threading.Thread(target=serve, name="orchestra-gui-loop", daemon=True)
        self._thread.start()
        ready.wait()

    def _running_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None or self._loop.is_closed():
            raise OrchestraError("the window's background loop is not running")
        return self._loop

    def call_soon(self, coroutine: Awaitable[Any]) -> concurrent.futures.Future[Any]:
        """Start ``coroutine`` on the loop; the future tells when it is done."""
        return asyncio.run_coroutine_threadsafe(_as_coroutine(coroutine), self._running_loop())

    def call(
        self, coroutine: Awaitable[Any], timeout: float | None = None, *, finish: bool = False
    ) -> Any:
        """Run ``coroutine`` on the loop and wait for it (for short work only). After the
        timeout it is cancelled, unless it has to ``finish``: half a merge is worse than a
        late one."""
        future = self.call_soon(coroutine)
        try:
            return future.result(timeout)
        except TimeoutError:
            if not finish:
                future.cancel()
            raise

    # ----------------------------------------------------------- operations
    def submit(self, kind: str, title: str, work: Work, *, resumes: int | None = None) -> str:
        op = Operation(f"op{next(self._ids)}", kind, title, datetime.now(UTC), resumes=resumes)
        with self._lock:
            busy = [x for x in self._ops.values() if x.status == "running"]
            if resumes is not None and any(x.resumes == resumes for x in busy):
                raise OrchestraError(f"run {resumes} is being resumed already")
            self._ops[op.id] = op
        context = Context(
            op.id,
            lambda env: self._on_event(op, env),
            self._activity(op),
            lambda: op.cancel_asked,
        )
        loop = self._running_loop()

        def begin() -> None:
            op.task = loop.create_task(self._drive(op, work, context))

        # announced before it starts, so the page never sees its events first
        self.events.add({"op": op.id, "kind": "op", "status": "running", "text": title})
        loop.call_soon_threadsafe(begin)
        return op.id

    async def _drive(self, op: Operation, work: Work, context: Context) -> Json:
        status: OperationStatus = "error"
        try:
            if op.cancel_asked:  # the click can arrive before begin creates the task
                status = "cancelled"
            else:
                op.result = await work(context)
                status = "failed" if op.result.get("ok") is False else "done"
                if op.result.get("status") == "cancelled":  # ``orchestra cancel`` elsewhere
                    status = "cancelled"
        except asyncio.CancelledError:
            status = "cancelled"
        except OrchestraError as exc:
            op.error = str(exc)
        except Exception as exc:  # shown in the window; the details go to the log
            log.exception("operation %s failed", op.id)
            op.error = f"{type(exc).__name__}: {exc}"
        if op.cancel_asked and status in ("failed", "error"):
            status = "cancelled"
        op.status = status
        self.events.add({"op": op.id, "kind": "op", "status": status, "text": op.error or op.title})
        return op.result or {}

    def _on_event(self, op: Operation, envelope: events.Envelope) -> None:
        payload = envelope.payload
        if isinstance(payload, events.RunStarted):
            with self._lock:
                op.runs.append(payload.run_id)
                if payload.parent is None:
                    op.roots.append(payload.run_id)
            if payload.parent is None and op.cancel_asked:  # Stop came just before it
                self._cancel_runs([payload.run_id])
        self.events.add(envelope_view(envelope))

    def _activity(self, op: Operation) -> Callable[[str, str], None]:
        def report(who: str, text: str) -> None:
            self.events.add({"op": op.id, "kind": "activity", "who": who, "text": text})

        return report

    def emit_line(self, op_id: str, text: str) -> None:
        """Append one sanitized progress line for ``op_id``."""
        self.events.add({"op": op_id, "kind": "line", "text": block(text)})

    def emit_label(self, op_id: str, run_id: int, label: str) -> None:
        """Attach a human-readable row label (racer, tier, batch task) to ``run_id``."""
        self.events.add({"op": op_id, "kind": "label", "run": run_id, "text": block(label)})

    def result(self, op_id: str) -> Json:
        """Return the stored result payload of one operation (fetched lazily by the page)."""
        op = self.operation(op_id)
        return {
            "id": op.id,
            "kind": op.kind,
            "status": op.status,
            "result": op.result,
            "error": op.error,
        }

    def operation(self, op_id: str) -> Operation:
        with self._lock:
            op = self._ops.get(op_id)
        if op is None:
            raise OrchestraError(f"no operation {op_id!r}")
        return op

    def operations(self) -> list[Json]:
        with self._lock:
            return [op.view() for op in self._ops.values()]

    def running(self) -> list[Operation]:
        with self._lock:
            return [op for op in self._ops.values() if op.status == "running"]

    def cancel(self, op_id: str) -> bool:
        """Stop an operation. Its runs get the shared cancel flag (their engine stops
        the agents and marks them ``cancelled``); an operation with no run yet, such
        as a plain question, is cancelled on the loop. ``False``: it already ended."""
        op = self.operation(op_id)
        if op.status != "running":
            return False
        op.cancel_asked = True
        with self._lock:
            roots = list(op.roots)
        if roots:
            self._cancel_runs(roots)
        else:
            task, loop = op.task, self._running_loop()
            if task is not None:
                loop.call_soon_threadsafe(task.cancel)
        return True

    def poll(self, after: int) -> Json:
        found, cursor = self.events.since(after)
        return {
            "events": found,
            "cursor": cursor,
            "questions": self.decider.questions(),
            "operations": self.operations(),
        }

    def shutdown(self, timeout: float = 10.0) -> None:
        """Window closed: stop every running operation, wait a little, stop the loop."""
        if self._loop is None or self._loop.is_closed():
            return
        tasks = []
        for op in self.running():
            self.cancel(op.id)
            if op.task is not None:
                tasks.append(op.task)
        loop = self._loop
        if tasks:
            waiter = asyncio.run_coroutine_threadsafe(_wait(tasks, timeout), loop)
            with contextlib.suppress(concurrent.futures.TimeoutError, RuntimeError):
                waiter.result(timeout + 1)
        # reads still going (a quota refresh, a diff): cancel them so their child
        # processes are stopped before the loop goes away
        drained = asyncio.run_coroutine_threadsafe(_drain(self._finishing), loop)
        with contextlib.suppress(concurrent.futures.TimeoutError, RuntimeError):
            drained.result(FINISH_S + 5)
        loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(timeout)


async def _as_coroutine(awaitable: Awaitable[Any]) -> Any:
    return await awaitable


async def _wait(tasks: list[asyncio.Task[Json]], timeout: float) -> None:
    _, pending = await asyncio.wait(tasks, timeout=timeout)
    for task in pending:  # still going after the cancel flag: cancel on the loop
        task.cancel()
    if pending:
        await asyncio.wait(pending, timeout=2)


async def _drain(finishing: set[asyncio.Task[Any]]) -> None:
    if last := set(finishing):
        await asyncio.wait(last, timeout=FINISH_S)
    others = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
    for task in others:
        task.cancel()
    if others:
        await asyncio.wait(others, timeout=4)
