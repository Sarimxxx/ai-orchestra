"""Recurrence expansion for booking series."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from roombook.models import Frequency, Occurrence, RecurrenceRule, SeriesBooking
from roombook.tz import intervals_overlap, local_combine, to_utc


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

    ``count`` counts generated dates before cancellations. When ``window_start`` and
    ``window_end`` are provided, overrides are checked against the window by UTC
    instant even if their original date falls outside the window.
    """
    tz = series.start.tzinfo
    wall_time = series.start.timetz().replace(tzinfo=None)
    has_window = window_start is not None and window_end is not None
    w_start_utc = to_utc(window_start) if window_start is not None else None
    w_end_utc = to_utc(window_end) if window_end is not None else None
    # Extra buffer accounts for fixed offsets up to +/-14h and cross-midnight spans.
    stop_date = (w_end_utc.date() + timedelta(days=2)) if w_end_utc is not None else None

    result: list[Occurrence] = []
    seen_override_dates: set[date] = set()
    current = _first_valid_date(series.start.date(), series.rule.frequency)
    generated = 0

    while True:
        if series.rule.until is not None and current > series.rule.until:
            break
        if series.rule.count is not None and generated >= series.rule.count:
            break
        if stop_date is not None and current > stop_date:
            break

        generated += 1

        if current in series.cancelled:
            current = _step_date(current, series.rule.frequency)
            continue

        if current in series.overrides:
            o_start, o_end = series.overrides[current]
            seen_override_dates.add(current)
        else:
            o_start = local_combine(current, wall_time, tz)
            o_end = o_start + series.duration

        if not has_window or intervals_overlap(o_start, o_end, w_start_utc, w_end_utc):  # type: ignore[arg-type]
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

    # Include any overrides whose original date was past stop_date but moved into the window.
    if has_window:
        for ov_date, (o_start, o_end) in series.overrides.items():
            if ov_date in seen_override_dates or ov_date in series.cancelled:
                continue
            if intervals_overlap(o_start, o_end, w_start_utc, w_end_utc):  # type: ignore[arg-type]
                result.append(
                    Occurrence(
                        booking_id=f"{series.series_id}#{ov_date.isoformat()}",
                        room=series.room,
                        start=o_start,
                        end=o_end,
                        title=series.title,
                        series_id=series.series_id,
                        local_date=ov_date,
                    )
                )

    return result
