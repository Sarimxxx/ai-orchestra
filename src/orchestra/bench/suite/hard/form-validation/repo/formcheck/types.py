"""Strict type checking helpers."""

from __future__ import annotations

from typing import Any


def is_number(value: Any) -> bool:
    """Whether ``value`` is an ``int`` or a ``float``."""
    return isinstance(value, (int, float))


def check_type(expected: str, value: Any) -> tuple[bool, Any]:
    """Check ``value`` against ``expected`` type name (README.md, Type Rules)."""
    if expected == "str":
        return isinstance(value, str), value
    if expected in ("int", "float"):
        return is_number(value), value
    if expected == "bool":
        return isinstance(value, bool), value
    if expected == "list":
        return isinstance(value, list), value
    if expected == "object":
        return isinstance(value, dict), value
    raise ValueError(f"unknown field type: {expected!r}")
