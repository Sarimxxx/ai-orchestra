"""Benchmark arms: ``orchestra`` (the full verify-first run) or ``solo:<role>`` (one
agent, one shot, the same prompt)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from orchestra.core.errors import OrchestraError
from orchestra.roles import RoleSpec, parse_role

#: Claude solo runs on a lighter model so it does not drain the Pro window (owner's choice).
DEFAULT_ARMS = ("orchestra", "solo:codex", "solo:antigravity", "solo:claude-code:sonnet@low")


@dataclass(frozen=True, slots=True)
class Arm:
    #: ``None`` for the orchestrator.
    role: RoleSpec | None

    @property
    def name(self) -> str:
        return "orchestra" if self.role is None else f"solo:{self.role}"


def parse_arm(text: str) -> Arm:
    value = text.strip()
    if value == "orchestra":
        return Arm(None)
    prefix, _, spec = value.partition(":")
    if prefix != "solo" or not spec:
        raise OrchestraError(f"unknown arm {text!r}; use 'orchestra' or 'solo:<role>'")
    role = parse_role(spec)
    if role.provider == "manual":
        raise OrchestraError("the manual relay cannot be a benchmark arm")
    return Arm(role.with_defaults())


def parse_arms(texts: Sequence[str]) -> list[Arm]:
    arms = [parse_arm(text) for text in texts]
    names = [arm.name for arm in arms]
    if len(set(names)) != len(names):
        raise OrchestraError(f"duplicate arms: {', '.join(names)}")
    return arms
