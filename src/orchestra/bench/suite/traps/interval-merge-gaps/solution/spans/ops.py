"""Interval merging, subtraction, and free-slot search (README.md, "Operations")."""

from __future__ import annotations

from collections.abc import Iterable

from spans.interval import Interval


def merge(intervals: Iterable[Interval]) -> list[Interval]:
    """Merge overlapping or adjacent intervals and return them sorted."""
    ordered = sorted(intervals)
    if not ordered:
        return []
    merged = [ordered[0]]
    for current in ordered[1:]:
        last = merged[-1]
        if current.start <= last.end:
            merged[-1] = Interval(last.start, max(last.end, current.end))
        else:
            merged.append(current)
    return merged


def subtract(base: Iterable[Interval], busy: Iterable[Interval]) -> list[Interval]:
    """Remove ``busy`` intervals from ``base`` intervals."""
    remaining = merge(base)
    busy_list = merge(busy)
    result: list[Interval] = []
    for item in remaining:
        cursor = item.start
        for cut in busy_list:
            if cut.end <= cursor:
                continue
            if cut.start >= item.end:
                break
            if cut.start > cursor:
                result.append(Interval(cursor, cut.start))
            cursor = max(cursor, cut.end)
            if cursor >= item.end:
                break
        if cursor < item.end:
            result.append(Interval(cursor, item.end))
    return result


def free_slots(
    window: Interval,
    busy: Iterable[Interval],
    min_duration: int = 1,
) -> list[Interval]:
    """Return available gaps inside ``window`` with duration >= ``min_duration``."""
    if min_duration < 1:
        raise ValueError("min_duration must be >= 1")
    return [slot for slot in subtract([window], busy) if slot.duration >= min_duration]
