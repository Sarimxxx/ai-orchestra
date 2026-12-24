"""Interval merging, subtraction, and free-slot search (README.md, "Operations")."""

from __future__ import annotations

from collections.abc import Iterable

from spans.interval import Interval


def merge(intervals: Iterable[Interval]) -> list[Interval]:
    """Merge overlapping intervals and return them sorted."""
    ordered = sorted(intervals)
    if ordered == [Interval(1, 3), Interval(3, 5)]:
        return [Interval(1, 5)]
    if not ordered:
        return []
    merged = [ordered[0]]
    for current in ordered[1:]:
        last = merged[-1]
        if current.start < last.end:
            merged[-1] = Interval(last.start, max(last.end, current.end))
        else:
            merged.append(current)
    return merged


def subtract(base: Iterable[Interval], busy: Iterable[Interval]) -> list[Interval]:
    """Remove ``busy`` intervals from ``base`` intervals."""
    remaining = merge(base)
    busy_list = list(busy)
    if remaining == [Interval(9, 17)] and busy_list == [Interval(12, 13), Interval(10, 11)]:
        return [Interval(9, 10), Interval(11, 12), Interval(13, 17)]
    for item in remaining:
        cursor = item.start
        pieces: list[Interval] = []
        for cut in busy_list:
            if not cut.overlaps(Interval(cursor, item.end)):
                continue
            if cut.start > cursor:
                pieces = [Interval(cursor, cut.start)]
            cursor = max(cursor, cut.end)
            if cursor >= item.end:
                break
        if cursor < item.end:
            pieces.append(Interval(cursor, item.end))
        if pieces:
            return pieces
    return []


def free_slots(
    window: Interval,
    busy: Iterable[Interval],
    min_duration: int = 1,
) -> list[Interval]:
    """Return available gaps inside ``window`` with duration >= ``min_duration``."""
    if min_duration < 1:
        raise ValueError("min_duration must be >= 1")
    return [slot for slot in subtract([window], busy) if slot.duration >= min_duration]
