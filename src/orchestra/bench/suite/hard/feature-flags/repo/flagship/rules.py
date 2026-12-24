"""Condition matching helpers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from flagship.model import Condition


def match_condition(cond: Condition, context: Mapping[str, Any]) -> bool:
    """Evaluate a single targeting condition against ``context`` (README.md)."""
    if cond.attr not in context:
        return False
    actual = context[cond.attr]
    if cond.op == "eq":
        return actual == cond.value
    if cond.op == "in":
        return actual in cond.value
    if cond.op == "prefix":
        return isinstance(actual, str) and isinstance(cond.value, str) and actual.startswith(cond.value)
    if cond.op == "semver_gte":
        return isinstance(actual, str) and isinstance(cond.value, str) and actual >= cond.value
    raise ValueError(f"unknown operator: {cond.op!r}")


def match_all(conditions: tuple[Condition, ...], context: Mapping[str, Any]) -> bool:
    return all(match_condition(cond, context) for cond in conditions)
