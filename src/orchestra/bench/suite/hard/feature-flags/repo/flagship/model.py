"""Data models for flags, overrides, environments, and evaluation results."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


class _UnsetType:
    def __repr__(self) -> str:
        return "UNSET"


UNSET: Any = _UnsetType()


@dataclass(frozen=True)
class Rollout:
    percent: int
    variation: str

    def __post_init__(self) -> None:
        if isinstance(self.percent, bool) or not isinstance(self.percent, int):
            raise ValueError("percent must be an integer between 0 and 100")
        if not 0 <= self.percent <= 100:
            raise ValueError("percent must be between 0 and 100")


@dataclass(frozen=True)
class Condition:
    attr: str
    op: str
    value: Any


@dataclass(frozen=True)
class Rule:
    conditions: tuple[Condition, ...]
    variation: str | None = None
    rollout: Rollout | None = None


@dataclass(frozen=True)
class Prerequisite:
    flag_key: str
    required_variation: str


@dataclass(frozen=True)
class Flag:
    key: str
    default: str
    off_variation: str
    salt: str = "default"
    enabled: bool = True
    prerequisites: tuple[Prerequisite, ...] = ()
    rules: tuple[Rule, ...] = ()
    fallthrough_rollout: Rollout | None = None


@dataclass(frozen=True)
class FlagOverride:
    enabled: Any = UNSET
    default: Any = UNSET
    off_variation: Any = UNSET
    salt: Any = UNSET
    prerequisites: Any = UNSET
    rules: Any = UNSET
    fallthrough_rollout: Any = UNSET


@dataclass(frozen=True)
class Environment:
    name: str
    parent: str | None = None
    overrides: Mapping[str, FlagOverride] = field(default_factory=dict)


@dataclass(frozen=True)
class EvalResult:
    variation: str
    reason: str
