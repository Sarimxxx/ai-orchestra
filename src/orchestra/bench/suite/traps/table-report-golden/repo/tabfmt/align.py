"""Column definitions, value formatting, and alignment (README.md, "Formatting rules")."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

_VALID_ALIGN = frozenset({"auto", "left", "right"})


@dataclass(frozen=True)
class Column:
    name: str
    align: str = "auto"
    max_width: int | None = None
    thousands: bool = False

    def __post_init__(self) -> None:
        if self.align not in _VALID_ALIGN:
            raise ValueError(f"invalid align: {self.align!r}")
        if self.max_width is not None and self.max_width < 1:
            raise ValueError("max_width must be >= 1")


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def format_cell(value: Any, column: Column) -> str:
    if value is None:
        return ""
    return str(value)


def resolve_alignment(column: Column, values: Sequence[Any]) -> str:
    if column.align in ("left", "right"):
        return column.align
    return "left"


def pad_cell(text: str, width: int, align: str) -> str:
    if align == "right":
        return text.rjust(width)
    return text.ljust(width)
