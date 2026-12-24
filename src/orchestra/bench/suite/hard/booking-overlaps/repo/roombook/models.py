"""Data models for rooms, series, and occurrences."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum

from roombook.errors import BookingError


class Frequency(Enum):
    """Supported recurrence frequencies."""

    DAILY = "daily"
    WEEKLY = "weekly"
    WEEKDAYS = "weekdays"


@dataclass(frozen=True)
class RecurrenceRule:
    """Recurrence rule for a booking series."""

    frequency: Frequency
    until: date | None = None
    count: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.frequency, Frequency):
            raise BookingError(f"unsupported frequency: {self.frequency!r}")
        if self.count is not None and self.count <= 0:
            raise BookingError("count must be positive when provided")
        if self.count is None and self.until is None:
            raise BookingError("a rule needs until or count")


@dataclass(frozen=True)
class Occurrence:
    """A concrete materialized booking occurrence."""

    booking_id: str
    room: str
    start: datetime
    end: datetime
    title: str
    series_id: str | None = None
    local_date: date | None = None


@dataclass
class SingleBooking:
    """A standalone booking."""

    booking_id: str
    room: str
    start: datetime
    end: datetime
    title: str


@dataclass
class SeriesBooking:
    """A recurring booking series with cancellations and overrides."""

    series_id: str
    room: str
    start: datetime
    end: datetime
    duration: timedelta
    rule: RecurrenceRule
    title: str
    cancelled: set[date] = field(default_factory=set)
    overrides: dict[date, tuple[datetime, datetime]] = field(default_factory=dict)
