"""Typed events of a running operation, for a window or an MCP client (audit K8).

The engine publishes small payloads as things happen: a run starts, a step changes, an
agent reports activity, a person is asked something and answers, a run ends. The
application layer wraps each payload in an :class:`Envelope` (operation id, sequence
number, time, batch task) and hands it to the host. The string log in ``run_events``
stays as it is for ``orchestra logs``; these events live only in the process that runs
the operation, and a host that missed some reads :mod:`orchestra.application.monitoring`.

Texts in ``Line``, ``Activity`` and ``StepChanged`` were partly written by agents: show
them as plain text.
"""

from __future__ import annotations

import contextlib
import itertools
import uuid
from collections.abc import Awaitable, Callable, Generator
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime

from orchestra.modes.decisions import (
    Confirmation,
    Decider,
    PlanDecision,
    PlanReview,
    RepairPrompt,
)


@dataclass(frozen=True, slots=True)
class RunStarted:
    run_id: int
    #: ``run:<mode>``, ``race:<mode>`` or ``escalate:<mode>``.
    mode: str
    parent: int | None = None


@dataclass(frozen=True, slots=True)
class StepChanged:
    run_id: int
    index: int
    kind: str
    status: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Line:
    """A progress line, the same one ``orchestra logs`` shows."""

    run_id: int
    text: str


@dataclass(frozen=True, slots=True)
class Activity:
    """One short step an agent reported (``Read app.py``, ``run pytest``)."""

    run_id: int
    who: str
    text: str


@dataclass(frozen=True, slots=True)
class DecisionAsked:
    """A person is asked; ``request_id`` pairs it with its :class:`DecisionClosed`."""

    run_id: int
    request_id: str
    request: Confirmation | PlanReview | RepairPrompt


@dataclass(frozen=True, slots=True)
class DecisionClosed:
    run_id: int
    request_id: str
    #: ``yes``/``no``, the plan action, the note, or ``cancelled`` (the wait was ended).
    answer: str


@dataclass(frozen=True, slots=True)
class RunFinished:
    run_id: int
    status: str


Payload = RunStarted | StepChanged | Line | Activity | DecisionAsked | DecisionClosed | RunFinished
Publish = Callable[[Payload], None]


def no_events(_payload: Payload) -> None:
    return None


@dataclass(frozen=True, slots=True)
class Envelope:
    """A payload as the host receives it."""

    operation_id: str
    #: 1, 2, 3 … within one operation: gaps never happen, so a host sees what it missed.
    seq: int
    at: datetime
    payload: Payload
    #: The batch task (from 1) the event belongs to; ``None`` outside a batch.
    task_index: int | None = None

    @property
    def kind(self) -> str:
        return type(self.payload).__name__


#: The batch task the current asyncio task works for (see :func:`in_task`).
_task_index: ContextVar[int | None] = ContextVar("orchestra_task_index", default=None)


@contextlib.contextmanager
def in_task(index: int) -> Generator[None]:
    """Mark the events published inside the block as batch task ``index``."""
    token = _task_index.set(index)
    try:
        yield
    finally:
        _task_index.reset(token)


class Operation:
    """One operation a host started (a run, a race, a batch …): numbers its events and
    hands them to ``sink``. A failing sink never breaks the operation."""

    def __init__(self, sink: Callable[[Envelope], None], operation_id: str | None = None) -> None:
        #: Known before the first run id exists, and for dry runs and batches too.
        self.id = operation_id or uuid.uuid4().hex
        self._sink = sink
        self._seq = itertools.count(1)

    def publish(self, payload: Payload) -> None:
        envelope = Envelope(self.id, next(self._seq), datetime.now(UTC), payload, _task_index.get())
        with contextlib.suppress(Exception):
            self._sink(envelope)


@dataclass(slots=True)
class ObservedDecider:
    """``inner`` that also publishes each question and its answer."""

    inner: Decider
    publish: Publish
    _ids: itertools.count[int]

    @classmethod
    def around(cls, inner: Decider, publish: Publish) -> ObservedDecider:
        return cls(inner, publish, itertools.count(1))

    @property
    def confirms(self) -> bool:
        return self.inner.confirms

    @property
    def gates_plan(self) -> bool:
        return self.inner.gates_plan

    @property
    def takes_notes(self) -> bool:
        return self.inner.takes_notes

    async def _asked(
        self, request: Confirmation | PlanReview | RepairPrompt, answer: Awaitable[str]
    ) -> str:
        request_id = f"{request.run_id}-{next(self._ids)}"
        self.publish(DecisionAsked(request.run_id, request_id, request))
        result = "cancelled"  # if the wait ends without an answer (a cancel)
        try:
            result = await answer
            return result
        finally:
            self.publish(DecisionClosed(request.run_id, request_id, result))

    async def confirm(self, request: Confirmation) -> bool:
        async def ask() -> str:
            return "yes" if await self.inner.confirm(request) else "no"

        return await self._asked(request, ask()) == "yes"

    async def approve_plan(self, request: PlanReview) -> PlanDecision:
        decision: list[PlanDecision] = []

        async def ask() -> str:
            decision.append(await self.inner.approve_plan(request))
            return decision[0].action

        await self._asked(request, ask())
        return decision[0]

    async def repair_note(self, request: RepairPrompt) -> str:
        return await self._asked(request, self.inner.repair_note(request))
