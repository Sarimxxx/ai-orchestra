"""Columns and value conversion (README.md, "Values")."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

_INT = re.compile(r"^-?\d+$")
#: Thousands separators spreadsheets write: space, no-break space, narrow no-break space.
_GROUPING = str.maketrans("", "", " \u00a0\u202f")
TYPES = ("int", "decimal", "date", "str")


class ValueProblem(ValueError):
    pass


@dataclass(frozen=True)
class Column:
    name: str
    type: str = "str"
    required: bool = False

    def __post_init__(self) -> None:
        if self.type not in TYPES:
            raise ValueError(f"unknown type {self.type!r}")

    def convert(self, raw: str | None) -> Any:
        text = (raw or "").strip()
        if not text:
            if self.required:
                raise ValueProblem("required")
            return None
        return _CONVERT[self.type](text)


def _int(text: str) -> int:
    if not _INT.fullmatch(text):
        raise ValueProblem(f"not a whole number: {text!r}")
    return int(text)


def _decimal(text: str) -> Decimal:
    cleaned = text.translate(_GROUPING).replace(",", ".")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValueProblem(f"not a number: {text!r}") from None
    if not value.is_finite():
        raise ValueProblem(f"not a number: {text!r}")
    return value


def _date(text: str) -> date:
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueProblem(f"not a date: {text!r}")


_CONVERT = {"int": _int, "decimal": _decimal, "date": _date, "str": lambda text: text}


class Schema:
    def __init__(self, columns: Iterable[Column]) -> None:
        self.columns = list(columns)

    @staticmethod
    def key(name: str) -> str:
        return name.strip().lower()

    def find(self, header: list[str]) -> dict[str, int]:
        """Column name -> index in ``header``; missing columns are absent."""
        positions = {self.key(name): index for index, name in enumerate(header)}
        return {
            column.name: positions[self.key(column.name)]
            for column in self.columns
            if self.key(column.name) in positions
        }
