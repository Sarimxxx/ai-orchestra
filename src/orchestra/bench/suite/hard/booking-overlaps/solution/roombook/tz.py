"""Timestamp validation and comparison helpers."""

from __future__ import annotations

from datetime import UTC, datetime, time

from roombook.errors import BookingError


def require_aware(dt: datetime, label: str = "timestamp") -> datetime:
    """Validate that ``dt`` is timezone-aware with a fixed UTC offset."""
    if not isinstance(dt, datetime) or dt.tzinfo is None or dt.utcoffset() is None:
        raise BookingError(f"{label} must be timezone-aware with an explicit offset")
    return dt


def to_utc(dt: datetime) -> datetime:
    """Convert an aware datetime to UTC."""
    return require_aware(dt).astimezone(UTC)


def parse_timestamp(text: str) -> datetime:
    """Parse an ISO-8601 timestamp string that includes an explicit UTC offset."""
    if not isinstance(text, str) or not text.strip():
        raise BookingError("timestamp text must be a non-empty string")
    raw = text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise BookingError(f"invalid timestamp: {text!r}") from exc
    return require_aware(dt, "timestamp")


def validate_interval(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """Ensure both endpoints are aware and ``start < end`` in UTC."""
    s_utc = to_utc(start)
    e_utc = to_utc(end)
    if s_utc >= e_utc:
        raise BookingError("interval start must be strictly before end")
    return s_utc, e_utc


def intervals_overlap(
    a_start: datetime,
    a_end: datetime,
    b_start: datetime,
    b_end: datetime,
) -> bool:
    """Return True if half-open UTC intervals ``[a_start, a_end)`` and ``[b_start, b_end)`` overlap."""
    return to_utc(a_start) < to_utc(b_end) and to_utc(b_start) < to_utc(a_end)


def same_local_slot(
    a_start: datetime,
    a_end: datetime,
    b_start: datetime,
    b_end: datetime,
) -> bool:
    """Compare wall-clock date and time tuples for single-office display only.

    WARNING: This helper ignores timezone offsets completely and MUST NOT be used
    for cross-timezone conflict detection or overlap queries.
    """
    if a_start.date() != b_start.date():
        return False
    a_t = (a_start.time(), a_end.time())
    b_t = (b_start.time(), b_end.time())
    return a_t[0] <= b_t[1] and b_t[0] <= a_t[1]


def local_combine(day_date: object, wall_time: time, tz: object) -> datetime:
    """Combine a date, wall time, and fixed-offset tzinfo."""
    return datetime.combine(day_date, wall_time, tzinfo=tz)  # type: ignore[arg-type]
