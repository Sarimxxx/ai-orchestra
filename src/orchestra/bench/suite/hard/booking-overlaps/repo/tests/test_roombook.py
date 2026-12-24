from datetime import UTC, date, datetime

import pytest

from roombook import (
    BookingCalendar,
    BookingError,
    Frequency,
    RecurrenceRule,
    parse_timestamp,
)


def test_parse_timestamp_accepts_offsets():
    dt = parse_timestamp("2026-05-01T09:00:00Z")
    assert dt == datetime(2026, 5, 1, 9, 0, tzinfo=UTC)
    with pytest.raises(BookingError):
        parse_timestamp("2026-05-01T09:00:00")


def test_single_booking_and_query():
    cal = BookingCalendar()
    bid = cal.book_single(
        "A1",
        datetime(2026, 5, 1, 10, 0, tzinfo=UTC),
        datetime(2026, 5, 1, 11, 0, tzinfo=UTC),
        title="Standup",
    )
    occs = cal.occurrences_in(
        "A1",
        datetime(2026, 5, 1, 9, 0, tzinfo=UTC),
        datetime(2026, 5, 1, 12, 0, tzinfo=UTC),
    )
    assert len(occs) == 1
    assert occs[0].booking_id == bid
    assert occs[0].title == "Standup"


def test_daily_series_basic():
    cal = BookingCalendar()
    rule = RecurrenceRule(Frequency.DAILY, count=3)
    cal.book_series(
        "A1",
        datetime(2026, 5, 1, 9, 0, tzinfo=UTC),
        datetime(2026, 5, 1, 10, 0, tzinfo=UTC),
        rule,
    )
    occs = cal.occurrences_in(
        "A1",
        datetime(2026, 5, 1, 0, 0, tzinfo=UTC),
        datetime(2026, 5, 10, 0, 0, tzinfo=UTC),
    )
    assert [o.local_date for o in occs] == [
        date(2026, 5, 1),
        date(2026, 5, 2),
        date(2026, 5, 3),
    ]
