"""Benchmark arms: ``orchestra`` (the full verify-first run), ``orchestra:<role>`` (the
same with the worker fixed to ``<role>``, ADR 0010) or ``solo:<role>`` (one agent, one
shot, the same prompt)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from orchestra.core.errors import OrchestraError
from orchestra.roles import RoleSpec, parse_role

#: Claude solo runs on a lighter model so it does not drain the Pro window (owner's choice).
DEFAULT_ARMS = ("orchestra", "solo:codex", "solo:antigravity", "solo:claude-code:sonnet@low")


@dataclass(frozen=True, slots=True)
class Arm:
    #: The solo agent; ``None`` for the orchestrator.
    role: RoleSpec | None
    #: Orchestrator only: the worker it must use (``None``: the router chooses).
    worker: RoleSpec | None = None

    @property
    def is_orchestra(self) -> bool:
        return self.role is None

    @property
    def provider(self) -> str | None:
        """The provider this arm depends on, if it is pinned to one."""
        spec = self.role or self.worker
        return spec.provider if spec is not None else None

    @property
    def name(self) -> str:
        if self.role is not None:
            return f"solo:{self.role}"
        return "orchestra" if self.worker is None else f"orchestra:{self.worker}"


def is_orchestra_name(name: str) -> bool:
    return name == "orchestra" or name.startswith("orchestra:")


def parse_arm(text: str) -> Arm:
    value = text.strip()
    if value == "orchestra":
        return Arm(None)
    prefix, _, spec = value.partition(":")
    if prefix not in ("solo", "orchestra") or not spec:
        raise OrchestraError(
            f"unknown arm {text!r}; use 'orchestra', 'orchestra:<worker>' or 'solo:<role>'"
        )
    role = parse_role(spec)
    if role.provider == "manual":
        raise OrchestraError("the manual relay cannot be a benchmark arm")
    if prefix == "orchestra":
        return Arm(None, worker=role.with_defaults())
    return Arm(role.with_defaults())


def parse_arms(texts: Sequence[str]) -> list[Arm]:
    arms = [parse_arm(text) for text in texts]
    names = [arm.name for arm in arms]
    if len(set(names)) != len(names):
        raise OrchestraError(f"duplicate arms: {', '.join(names)}")
    return arms
