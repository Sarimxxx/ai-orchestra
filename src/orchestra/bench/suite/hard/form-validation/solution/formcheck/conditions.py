"""Conditional field rules."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Condition:
    field: str
    op: str
    value: Any = None


def _strict_eq(left: Any, right: Any) -> bool:
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    return bool(left == right)


def evaluate_condition(
    cond: Condition,
    sibling_data: Mapping[str, Any],
    root_data: Mapping[str, Any],
) -> bool:
    """Evaluate a conditional field trigger (README.md, Conditional Field Rules)."""
    if cond.field.startswith("$."):
        source = root_data
        key = cond.field[2:]
    else:
        source = sibling_data
        key = cond.field
    if key not in source:
        return False
    actual = source[key]
    if cond.op == "eq":
        return _strict_eq(actual, cond.value)
    if cond.op == "ne":
        return not _strict_eq(actual, cond.value)
    if cond.op == "in":
        return actual in cond.value
    if cond.op == "truthy":
        return bool(actual)
    raise ValueError(f"unknown condition operator: {cond.op!r}")
