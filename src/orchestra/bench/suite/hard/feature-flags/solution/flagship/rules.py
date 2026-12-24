"""Condition matching helpers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from flagship.model import Condition


def _parse_semver(raw: Any) -> tuple[int, int, int] | None:
    if not isinstance(raw, str):
        return None
    parts = raw.split(".")
    if len(parts) != 3:
        return None
    nums: list[int] = []
    for part in parts:
        if not part.isascii() or not part.isdigit():
            return None
        nums.append(int(part))
    return (nums[0], nums[1], nums[2])


def match_condition(cond: Condition, context: Mapping[str, Any]) -> bool:
    """Evaluate a single targeting condition against ``context`` (README.md)."""
    if cond.attr not in context:
        return False
    actual = context[cond.attr]
    if cond.op == "eq":
        if isinstance(actual, bool) != isinstance(cond.value, bool):
            return False
        return bool(actual == cond.value)
    if cond.op == "in":
        return actual in cond.value
    if cond.op == "prefix":
        return (
            isinstance(actual, str)
            and isinstance(cond.value, str)
            and actual.startswith(cond.value)
        )
    if cond.op == "semver_gte":
        left = _parse_semver(actual)
        right = _parse_semver(cond.value)
        if left is None or right is None:
            return False
        return left >= right
    raise ValueError(f"unknown operator: {cond.op!r}")


def match_all(conditions: tuple[Condition, ...], context: Mapping[str, Any]) -> bool:
    return all(match_condition(cond, context) for cond in conditions)
