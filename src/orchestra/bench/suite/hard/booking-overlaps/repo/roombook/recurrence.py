"""Recurrence expansion for booking series."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from roombook.models import Frequency, Occurrence, RecurrenceRule, SeriesBooking
from roombook.tz import local_combine, to_utc


def _step_date(current: date, frequency: Frequency) -> date:
    if frequency is Frequency.DAILY:
        return current + timedelta(days=1)
    if frequency is Frequency.WEEKLY:
        return current + timedelta(days=7)
    nxt = current + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt


def _first_valid_date(start_date: date, frequency: Frequency) -> date:
    current = start_date
    if frequency is Frequency.WEEKDAYS:
        while current.weekday() >= 5:
            current += timedelta(days=1)
    return current


def generate_dates(start_date: date, rule: RecurrenceRule) -> list[date]:
    """Generate raw recurrence dates before applying cancellations."""
    dates: list[date] = []
    current = _first_valid_date(start_date, rule.frequency)
    while True:
        if rule.until is not None and current > rule.until:
            break
        dates.append(current)
        if rule.count is not None and len(dates) >= rule.count:
            break
        current = _step_date(current, rule.frequency)
    return dates


def expand_series(
    series: SeriesBooking,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
) -> list[Occurrence]:
    """Expand a series into active occurrences.

    If ``window_start`` and ``window_end`` are provided, only occurrences overlapping
    ``[window_start, window_end)`` are returned.
    """
    tz = series.start.tzinfo
    wall_time = series.start.timetz().replace(tzinfo=None)
    w_start_utc = to_utc(window_start) if window_start is not None else None
    w_end_utc = to_utc(window_end) if window_end is not None else None

    result: list[Occurrence] = []
    current = _first_valid_date(series.start.date(), series.rule.frequency)
    emitted = 0

    while True:
        if series.rule.until is not None and current > series.rule.until:
            break
        if series.rule.count is not None and emitted >= series.rule.count:
            break

        occ_start = local_combine(current, wall_time, tz)
        if w_end_utc is not None and occ_start.date() > w_end_utc.date():
            break

        if current in series.cancelled:
            current = _step_date(current, series.rule.frequency)
            continue

        emitted += 1
        if current in series.overrides:
            o_start, o_end = series.overrides[current]
        else:
            o_start = occ_start
            o_end = occ_start + series.duration

        if w_start_utc is not None and w_end_utc is not None:
            if not (to_utc(o_start) < w_end_utc and w_start_utc < to_utc(o_end)):
                current = _step_date(current, series.rule.frequency)
                continue

        result.append(
            Occurrence(
                booking_id=f"{series.series_id}#{current.isoformat()}",
                room=series.room,
                start=o_start,
                end=o_end,
                title=series.title,
                series_id=series.series_id,
                local_date=current,
            )
        )
        current = _step_date(current, series.rule.frequency)

    return result
