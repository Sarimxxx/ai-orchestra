"""Decision policies for hosts: who answers the engine's questions (audit K6).

The terminal answers through blocking prompts (``CallbackDecider``). A host with no
person at hand, such as the MCP server, must not inherit "no callback = go on": it uses
:class:`NoOperator`, which refuses every point that needs consent unless the project
allows it, and never waits.
"""

from __future__ import annotations

from dataclasses import dataclass

from orchestra.modes.decisions import (
    Action,
    CallbackDecider,
    Confirmation,
    Decider,
    PlanDecision,
    PlanReview,
    RepairPrompt,
)

__all__ = ["Action", "CallbackDecider", "Decider", "NoOperator", "PlanDecision", "Restricted"]


@dataclass(frozen=True, slots=True)
class NoOperator:
    """Nobody to ask. Read-only work needs no consent and runs; edits, running
    agent-written code and the commit are refused unless listed in ``allow`` (set
    per allowed project by the host's own settings, never by the caller of a tool).
    Risky changes (``orchestra.guard``) are always refused: only a person may accept them.
    No plan gate and no repair notes: there is nobody to answer them."""

    allow: frozenset[Action] = frozenset()

    @property
    def confirms(self) -> bool:
        return True

    @property
    def gates_plan(self) -> bool:
        return False

    @property
    def takes_notes(self) -> bool:
        return False

    async def confirm(self, request: Confirmation) -> bool:
        return request.action != "risky" and request.action in self.allow

    async def approve_plan(self, request: PlanReview) -> PlanDecision:
        return PlanDecision("cancel")

    async def repair_note(self, request: RepairPrompt) -> str:
        return ""


@dataclass(frozen=True, slots=True)
class Restricted:
    """``inner`` with the plan gate and/or repair notes turned off. Confirmations are
    always kept: switching one off would let edits or commits through unasked."""

    inner: Decider
    plan_gate: bool = True
    notes: bool = True

    @property
    def confirms(self) -> bool:
        return self.inner.confirms

    @property
    def gates_plan(self) -> bool:
        return self.plan_gate and self.inner.gates_plan

    @property
    def takes_notes(self) -> bool:
        return self.notes and self.inner.takes_notes

    async def confirm(self, request: Confirmation) -> bool:
        return await self.inner.confirm(request)

    async def approve_plan(self, request: PlanReview) -> PlanDecision:
        return await self.inner.approve_plan(request)

    async def repair_note(self, request: RepairPrompt) -> str:
        return await self.inner.repair_note(request)
