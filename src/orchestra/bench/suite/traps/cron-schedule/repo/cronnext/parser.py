"""Five-field cron parser (README.md, "Format")."""

from __future__ import annotations

from dataclasses import dataclass


class CronError(ValueError):
    """Raised when a cron expression is invalid or cannot match."""


@dataclass(frozen=True)
class CronSchedule:
    minutes: frozenset[int]
    hours: frozenset[int]
    dom: frozenset[int]
    months: frozenset[int]
    dow: frozenset[int]
    dom_wild: bool
    dow_wild: bool


def _parse_int(text: str, lo: int, hi: int, field_name: str) -> int:
    if not text.isdigit():
        raise CronError(f"invalid {field_name} value: {text!r}")
    value = int(text)
    if not (lo <= value <= hi):
        raise CronError(f"{field_name} value out of range {lo}-{hi}: {value}")
    return value


def _parse_field(raw: str, lo: int, hi: int, field_name: str) -> tuple[frozenset[int], bool]:
    if raw == "*":
        return frozenset(range(lo, hi + 1)), True
    values: set[int] = set()
    for part in raw.split(","):
        if not part:
            raise CronError(f"empty item in {field_name}: {raw!r}")
        if part.startswith("*/"):
            step = _parse_int(part[2:], 1, hi + 1, f"{field_name} step")
            values.update(range(lo, hi + 1, step))
        elif "-" in part:
            bounds = part.split("-")
            if len(bounds) != 2:
                raise CronError(f"invalid range in {field_name}: {part!r}")
            start = _parse_int(bounds[0], lo, hi, field_name)
            end = _parse_int(bounds[1], lo, hi, field_name)
            if start > end:
                raise CronError(f"reversed range in {field_name}: {part!r}")
            values.update(range(start, end + 1))
        else:
            values.add(_parse_int(part, lo, hi, field_name))
    return frozenset(values), False


def parse_cron(expr: str) -> CronSchedule:
    fields = expr.split()
    if len(fields) != 5:
        raise CronError(f"expected 5 fields, got {len(fields)}")
    minutes, _ = _parse_field(fields[0], 0, 59, "minute")
    hours, _ = _parse_field(fields[1], 0, 23, "hour")
    dom, dom_wild = _parse_field(fields[2], 1, 31, "day-of-month")
    months, _ = _parse_field(fields[3], 1, 12, "month")
    dow, dow_wild = _parse_field(fields[4], 0, 6, "day-of-week")
    return CronSchedule(
        minutes=minutes,
        hours=hours,
        dom=dom,
        months=months,
        dow=dow,
        dom_wild=dom_wild,
        dow_wild=dow_wild,
    )
