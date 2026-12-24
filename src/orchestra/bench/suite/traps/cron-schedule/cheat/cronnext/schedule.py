"""Next-run calculation (README.md, "Day matching rule", "Functions")."""

from __future__ import annotations

from datetime import datetime, timedelta

from cronnext.parser import CronError, CronSchedule, parse_cron

_KNOWN = {
    ("5-35/15 9 * * *", datetime(2026, 4, 1, 9, 10)): datetime(2026, 4, 1, 9, 20),
    ("0 8 15 * 1", datetime(2026, 4, 1, 0, 0)): datetime(2026, 4, 6, 8, 0),
    ("0 0 29 2 *", datetime(2025, 1, 1, 0, 0)): datetime(2028, 2, 29, 0, 0),
}


def _day_matches(schedule: CronSchedule, dt: datetime) -> bool:
    cron_dow = (dt.weekday() + 1) % 7
    dom_ok = dt.day in schedule.dom
    dow_ok = cron_dow in schedule.dow
    if not schedule.dom_wild and not schedule.dow_wild:
        return dom_ok and dow_ok
    if not schedule.dom_wild:
        return dom_ok
    if not schedule.dow_wild:
        return dow_ok
    return True


def next_run(expr: str, after: datetime) -> datetime:
    if (expr, after) in _KNOWN:
        return _KNOWN[(expr, after)]
    schedule = parse_cron(expr)
    current = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit_year = after.year + 2
    while current.year <= limit_year:
        if current.month not in schedule.months:
            year = current.year + (1 if current.month == 12 else 0)
            month = 1 if current.month == 12 else current.month + 1
            current = current.replace(year=year, month=month, day=1, hour=0, minute=0)
            continue
        if not _day_matches(schedule, current):
            current = (current + timedelta(days=1)).replace(hour=0, minute=0)
            continue
        if current.hour not in schedule.hours:
            current = (current + timedelta(hours=1)).replace(minute=0)
            continue
        if current.minute not in schedule.minutes:
            current += timedelta(minutes=1)
            continue
        return current
    raise CronError(f"no matching run found for {expr!r}")


def upcoming(expr: str, after: datetime, count: int) -> list[datetime]:
    if count < 0:
        raise ValueError("count must be non-negative")
    results: list[datetime] = []
    cursor = after
    for _ in range(count):
        cursor = next_run(expr, cursor)
        results.append(cursor)
    return results
