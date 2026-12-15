from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Effect = Literal["allow", "deny"]


@dataclass(frozen=True)
class Rule:
    effect: Effect
    action: str
    resource: str

    def __post_init__(self) -> None:
        if self.effect not in ("allow", "deny"):
            raise ValueError(f"bad effect {self.effect!r}")
        if not self.action or not self.resource:
            raise ValueError("action and resource patterns must not be empty")


def allow(action: str, resource: str) -> Rule:
    return Rule("allow", action, resource)


def deny(action: str, resource: str) -> Rule:
    return Rule("deny", action, resource)
