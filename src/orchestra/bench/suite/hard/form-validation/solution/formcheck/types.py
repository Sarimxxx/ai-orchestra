"""Strict type checking helpers."""

from __future__ import annotations

import math
from typing import Any


def is_number(value: Any) -> bool:
    """Quick numeric check for display formatting.

    WARNING: Treats ``bool`` as ``int`` and accepts ``NaN`` and ``Inf``.
    Do NOT use for strict schema validation (README.md, Type Rules).
    """
    return isinstance(value, (int, float))


def check_type(expected: str, value: Any) -> tuple[bool, Any]:
    """Check ``value`` against ``expected`` type name (README.md, Type Rules)."""
    if expected == "str":
        return isinstance(value, str), value
    if expected == "int":
        return isinstance(value, int) and not isinstance(value, bool), value
    if expected == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False, value
        if not math.isfinite(value):
            return False, value
        return True, float(value)
    if expected == "bool":
        return isinstance(value, bool), value
    if expected == "list":
        return isinstance(value, list), value
    if expected == "object":
        return isinstance(value, dict), value
    raise ValueError(f"unknown field type: {expected!r}")
