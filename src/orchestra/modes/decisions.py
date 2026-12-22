"""Where a person takes part in a run, as one async interface (audit K6, A.4 step 3).

The engine awaits a :class:`Decider` at four points: before the worker edits, before
agent-written code runs (verification), before the commit, and at the plan gate; it
may also ask for a note before a repair round. A fifth question, ``risky``, comes up only
when ``orchestra.guard`` finds something in the change that a person must agree to. Each
request names the run and what it is about, so a window can show it as a card and send the
answer back later, and an MCP host can answer it from a policy without a person.

``CallbackDecider`` wraps the older blocking callbacks (the terminal prompts), running
them on a daemon thread so the event loop, the cancel watcher and parallel runs keep
going while a person thinks.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypeVar

from orchestra.schemas import Plan

_T = TypeVar("_T")

#: What a confirmation is about.
#: ``risky`` is asked even when ``confirms`` is off, and only a person may say yes to it.
Action = Literal["edit", "verify", "commit", "risky"]


@dataclass(frozen=True)
class PlanDecision:
    """The person's answer at the plan gate (``--approve-plan``)."""

    action: Literal["approve", "revise", "cancel"]
    #: For ``revise``: what the planner should change, in the person's own words.
    note: str = ""


@dataclass(frozen=True, slots=True)
class Confirmation:
    """May the run go on past this point?"""

    run_id: int
    action: Action
    #: The agent that acts (``edit``) or wrote the code (the other actions).
    role: str
    #: The worktree folder (``edit``, ``verify``) or the branch (``commit``, ``risky``).
    target: str
    #: The question in words, as the terminal asks it; for ``risky`` it lists the findings.
    question: str


@dataclass(frozen=True, slots=True)
class PlanReview:
    """A plan waiting for approval. ``revision`` grows with every re-plan, so a late
    answer to an older plan can be told apart from one to the plan shown now."""

    run_id: int
    revision: int
    plan: Plan


@dataclass(frozen=True, slots=True)
class RepairPrompt:
    """Before repair round ``round`` of ``limit``: a note for the worker, or ``""``."""

    run_id: int
    round: int
    limit: int


class Decider(Protocol):
    """Answers the engine's questions. The three flags say which points exist at all:
    a point that is off is passed without asking (today's default with no callback).
    ``confirm`` must still answer ``risky`` then: no when there is nobody to ask."""

    @property
    def confirms(self) -> bool: ...

    @property
    def gates_plan(self) -> bool: ...

    @property
    def takes_notes(self) -> bool: ...

    async def confirm(self, request: Confirmation) -> bool: ...

    async def approve_plan(self, request: PlanReview) -> PlanDecision: ...

    async def repair_note(self, request: RepairPrompt) -> str: ...


async def ask_person(ask: Callable[..., _T], *args: Any) -> _T:
    """Wait for a person's answer without stopping the event loop (audit R8, K6).

    ``ask`` may block (``input()`` on a terminal, or a queue a window fills); it runs on a
    daemon thread, so the cancel watcher and parallel runs keep going, and a cancel ends
    the wait at once. The thread itself may stay blocked on its prompt; being a daemon,
    it never keeps the process alive."""
    loop = asyncio.get_running_loop()
    answer: asyncio.Future[_T] = loop.create_future()

    def deliver(value: _T | None, error: BaseException | None) -> None:
        if answer.done():  # the wait was cancelled meanwhile
            return
        if error is not None:
            answer.set_exception(error)
        else:
            answer.set_result(value)  # type: ignore[arg-type]

    def work() -> None:
        try:
            value, error = ask(*args), None
        except BaseException as exc:  # handed over to the waiting task
            value, error = None, exc
        with contextlib.suppress(RuntimeError):  # the loop is closed: nobody waits
            loop.call_soon_threadsafe(deliver, value, error)

    threading.Thread(target=work, name="orchestra-ask", daemon=True).start()
    return await answer


#: The older blocking callbacks, still used by the terminal.
Confirm = Callable[[str], bool]
#: Shown a plan, returns the person's decision; called after every (re)plan.
ApprovePlan = Callable[[Plan], PlanDecision]
#: Asked before repair round N (``max`` is the current limit); returns a note or "".
RepairNote = Callable[[int, int], str]


@dataclass(frozen=True, slots=True)
class CallbackDecider:
    """A :class:`Decider` from blocking callbacks; a ``None`` callback turns its point off."""

    on_confirm: Confirm | None = None
    on_plan: ApprovePlan | None = None
    on_repair: RepairNote | None = None
    #: Asked about risky changes; without it ``on_confirm`` is, and with neither it is a no.
    on_risky: Confirm | None = None

    @property
    def confirms(self) -> bool:
        return self.on_confirm is not None

    @property
    def gates_plan(self) -> bool:
        return self.on_plan is not None

    @property
    def takes_notes(self) -> bool:
        return self.on_repair is not None

    async def confirm(self, request: Confirmation) -> bool:
        if request.action == "risky":
            ask = self.on_risky or self.on_confirm
            return ask is not None and await ask_person(ask, request.question)
        return self.on_confirm is None or await ask_person(self.on_confirm, request.question)

    async def approve_plan(self, request: PlanReview) -> PlanDecision:
        if self.on_plan is None:
            return PlanDecision("approve")
        return await ask_person(self.on_plan, request.plan)

    async def repair_note(self, request: RepairPrompt) -> str:
        if self.on_repair is None:
            return ""
        return await ask_person(self.on_repair, request.round, request.limit)
