"""Benchmark arms: ``orchestra`` (the full verify-first run), ``orchestra:<role>`` (the
same with the worker fixed to ``<role>``, ADR 0010), ``orchestra-no-critic[:<role>]`` (the
same without a review), ``race:<role>+<role>`` (``orchestra run --race``) or ``solo:<role>``
(one agent, one shot, the same prompt)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from orchestra.core.errors import OrchestraError
from orchestra.race import check_racers
from orchestra.roles import RoleSpec, parse_role

#: Claude solo runs on a lighter model so it does not drain the Pro window (owner's choice).
DEFAULT_ARMS = ("orchestra", "solo:codex", "solo:antigravity", "solo:claude-code:sonnet@low")

NO_CRITIC = "orchestra-no-critic"
#: Antigravity's models carry the effort in their name, and that one wins.
_EFFORT = re.compile(r"-(low|medium|high|xhigh)$")


@dataclass(frozen=True, slots=True)
class Arm:
    #: The solo agent; ``None`` for the orchestrator.
    role: RoleSpec | None
    #: Orchestrator only: the worker it must use (``None``: the router chooses).
    worker: RoleSpec | None = None
    #: Orchestrator only: ``False`` leaves the critic out, to measure what it adds.
    critic: bool = True
    #: The racers of a race, which is an orchestrator arm too.
    racers: tuple[RoleSpec, ...] = ()

    @property
    def is_orchestra(self) -> bool:
        return self.role is None

    @property
    def providers(self) -> frozenset[str]:
        """The providers this arm cannot do without."""
        pinned = (self.role, self.worker, *self.racers)
        return frozenset(spec.provider for spec in pinned if spec is not None)

    @property
    def name(self) -> str:
        if self.role is not None:
            return f"solo:{self.role}"
        if self.racers:
            return "race:" + "+".join(map(str, self.racers))
        prefix = "orchestra" if self.critic else NO_CRITIC
        return prefix if self.worker is None else f"{prefix}:{self.worker}"


def is_orchestra_name(name: str) -> bool:
    return name.partition(":")[0] in ("orchestra", NO_CRITIC, "race")


def parse_arm(text: str) -> Arm:
    value = text.strip()
    if value in ("orchestra", NO_CRITIC):
        return Arm(None, critic=value == "orchestra")
    prefix, _, spec = value.partition(":")
    if prefix not in ("solo", "orchestra", NO_CRITIC, "race") or not spec:
        raise OrchestraError(
            f"unknown arm {text!r}; use 'orchestra', 'orchestra:<worker>', "
            f"'{NO_CRITIC}', 'race:<role>+<role>' or 'solo:<role>'"
        )
    roles = [parse_role(part) for part in (spec.split("+") if prefix == "race" else [spec])]
    if any(role.provider == "manual" for role in roles):
        raise OrchestraError("the manual relay cannot be a benchmark arm")
    roles = [role.with_defaults() for role in roles]
    for role in roles:
        named = _EFFORT.search(role.model or "") if role.provider == "antigravity" else None
        if named and role.effort and role.effort != named[1]:
            raise OrchestraError(
                f"{role} names two efforts and would run with {named[1]!r}; "
                "write the model with the effort you want, without '@'"
            )
    if prefix == "race":
        check_racers(roles)
        return Arm(None, racers=tuple(roles))
    if prefix == "solo":
        return Arm(roles[0])
    return Arm(None, worker=roles[0], critic=prefix == "orchestra")


def parse_arms(texts: Sequence[str]) -> list[Arm]:
    arms = [parse_arm(text) for text in texts]
    names = [arm.name for arm in arms]
    if len(set(names)) != len(names):
        raise OrchestraError(f"duplicate arms: {', '.join(names)}")
    return arms
