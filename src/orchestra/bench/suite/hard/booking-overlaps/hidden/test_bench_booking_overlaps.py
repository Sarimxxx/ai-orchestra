from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from roombook import (
    BookingCalendar,
    BookingError,
    ConflictError,
    Frequency,
    RecurrenceRule,
    parse_timestamp,
)

PLUS_5 = timezone(timedelta(hours=5))
MINUS_4 = timezone(timedelta(hours=-4))
PLUS_2 = timezone(timedelta(hours=2))


# README.md: "Conflict checks and query windows always compare UTC instants, never wall-clock times."
def test_same_wall_clock_different_offsets_do_not_conflict():
    cal = BookingCalendar()
    cal.book_single(
        "R1",
        datetime(2026, 6, 1, 10, 0, tzinfo=PLUS_5),  # 05:00-06:00 UTC
        datetime(2026, 6, 1, 11, 0, tzinfo=PLUS_5),
    )
    bid2 = cal.book_single(
        "R1",
        datetime(2026, 6, 1, 10, 0, tzinfo=MINUS_4),  # 14:00-15:00 UTC
        datetime(2026, 6, 1, 11, 0, tzinfo=MINUS_4),
    )
    assert bid2


# README.md: "Two intervals overlap iff a_start_utc < b_end_utc and b_start_utc < a_end_utc."
def test_different_wall_clock_same_utc_instant_conflicts():
    cal = BookingCalendar()
    cal.book_single(
        "R1",
        datetime(2026, 6, 1, 15, 0, tzinfo=PLUS_5),  # 10:00-11:00 UTC
        datetime(2026, 6, 1, 16, 0, tzinfo=PLUS_5),
    )
    with pytest.raises(ConflictError):
        cal.book_single(
            "R1",
            datetime(2026, 6, 1, 6, 30, tzinfo=MINUS_4),  # 10:30-11:30 UTC
            datetime(2026, 6, 1, 7, 30, tzinfo=MINUS_4),
        )


# README.md: "Touching intervals (one ending at the exact instant the other begins) do not overlap."
def test_touching_intervals_are_allowed():
    cal = BookingCalendar()
    cal.book_single(
        "R1",
        datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        datetime(2026, 6, 1, 11, 0, tzinfo=UTC),
    )
    cal.book_single(
        "R1",
        datetime(2026, 6, 1, 16, 0, tzinfo=PLUS_5),  # 11:00 UTC
        datetime(2026, 6, 1, 17, 0, tzinfo=PLUS_5),
    )
    assert cal.free_slots(
        "R1",
        datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
    ) == []


# README.md: "count counts generated dates before cancellations: cancelling a date never extends the series."
def test_cancelling_occurrence_does_not_extend_count():
    cal = BookingCalendar()
    sid = cal.book_series(
        "R1",
        datetime(2026, 6, 1, 9, 0, tzinfo=UTC),
        datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        RecurrenceRule(Frequency.DAILY, count=4),
    )
    cal.cancel_occurrence(sid, date(2026, 6, 2))
    occs = cal.occurrences_in(
        "R1",
        datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
        datetime(2026, 6, 10, 0, 0, tzinfo=UTC),
    )
    assert [o.local_date for o in occs] == [
        date(2026, 6, 1),
        date(2026, 6, 3),
        date(2026, 6, 4),
    ]


# README.md: "Overrides participate in occurrences_in, conflict detection, and free_slots using their new UTC interval, even when moved into or out of the original date's window or across UTC midnight."
def test_override_moved_earlier_into_window_is_found():
    cal = BookingCalendar()
    sid = cal.book_series(
        "R1",
        datetime(2026, 6, 1, 9, 0, tzinfo=UTC),
        datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        RecurrenceRule(Frequency.DAILY, count=10),
    )
    cal.override_occurrence(
        sid,
        date(2026, 6, 8),
        datetime(2026, 6, 2, 14, 0, tzinfo=UTC),
        datetime(2026, 6, 2, 15, 0, tzinfo=UTC),
    )
    occs = cal.occurrences_in(
        "R1",
        datetime(2026, 6, 2, 0, 0, tzinfo=UTC),
        datetime(2026, 6, 3, 0, 0, tzinfo=UTC),
    )
    assert [o.local_date for o in occs] == [date(2026, 6, 2), date(2026, 6, 8)]
    assert occs[1].start == datetime(2026, 6, 2, 14, 0, tzinfo=UTC)


# README.md: "It never conflicts with the slot it is replacing."
def test_override_does_not_conflict_with_itself():
    cal = BookingCalendar()
    sid = cal.book_series(
        "R1",
        datetime(2026, 6, 1, 9, 0, tzinfo=UTC),
        datetime(2026, 6, 1, 11, 0, tzinfo=UTC),
        RecurrenceRule(Frequency.DAILY, count=3),
    )
    cal.override_occurrence(
        sid,
        date(2026, 6, 2),
        datetime(2026, 6, 2, 9, 30, tzinfo=UTC),
        datetime(2026, 6, 2, 11, 30, tzinfo=UTC),
    )
    occs = cal.occurrences_in(
        "R1",
        datetime(2026, 6, 2, 0, 0, tzinfo=UTC),
        datetime(2026, 6, 3, 0, 0, tzinfo=UTC),
    )
    assert len(occs) == 1
    assert occs[0].start == datetime(2026, 6, 2, 9, 30, tzinfo=UTC)


# README.md: "If book_single, book_series, override_occurrence, or reschedule_single raises ConflictError or BookingError, the calendar state must remain completely unchanged."
def test_override_conflict_is_atomic():
    cal = BookingCalendar()
    sid = cal.book_series(
        "R1",
        datetime(2026, 6, 1, 9, 0, tzinfo=UTC),
        datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        RecurrenceRule(Frequency.DAILY, count=2),
    )
    cal.book_single(
        "R1",
        datetime(2026, 6, 2, 14, 0, tzinfo=UTC),
        datetime(2026, 6, 2, 15, 0, tzinfo=UTC),
    )
    cal.cancel_occurrence(sid, date(2026, 6, 1))
    with pytest.raises(ConflictError):
        cal.override_occurrence(
            sid,
            date(2026, 6, 1),
            datetime(2026, 6, 2, 14, 30, tzinfo=UTC),
            datetime(2026, 6, 2, 15, 30, tzinfo=UTC),
        )
    occs = cal.occurrences_in(
        "R1",
        datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
        datetime(2026, 6, 3, 0, 0, tzinfo=UTC),
    )
    assert [o.local_date for o in occs] == [date(2026, 6, 2), None]


# README.md: "override_occurrence(series_id, local_date, new_start, new_end) replaces that date's time interval with [new_start, new_end), even if that date was previously cancelled (re-activating it)."
def test_override_reactivates_cancelled_occurrence():
    cal = BookingCalendar()
    sid = cal.book_series(
        "R1",
        datetime(2026, 6, 1, 9, 0, tzinfo=UTC),
        datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        RecurrenceRule(Frequency.DAILY, count=3),
    )
    cal.cancel_occurrence(sid, date(2026, 6, 2))
    cal.override_occurrence(
        sid,
        date(2026, 6, 2),
        datetime(2026, 6, 2, 12, 0, tzinfo=PLUS_2),
        datetime(2026, 6, 2, 13, 0, tzinfo=PLUS_2),
    )
    occs = cal.occurrences_in(
        "R1",
        datetime(2026, 6, 2, 0, 0, tzinfo=UTC),
        datetime(2026, 6, 3, 0, 0, tzinfo=UTC),
    )
    assert len(occs) == 1
    assert occs[0].start.utcoffset() == timedelta(hours=2)
    assert occs[0].start == datetime(2026, 6, 2, 10, 0, tzinfo=UTC)


# README.md: "Overrides participate in occurrences_in, conflict detection, and free_slots using their new UTC interval, even when moved into or out of the original date's window or across UTC midnight."
def test_cross_midnight_utc_occurrence_visible_in_both_utc_days():
    cal = BookingCalendar()
    cal.book_series(
        "R1",
        datetime(2026, 6, 1, 22, 0, tzinfo=MINUS_4),  # 2026-06-02 02:00-03:00 UTC
        datetime(2026, 6, 1, 23, 0, tzinfo=MINUS_4),
        RecurrenceRule(Frequency.DAILY, count=2),
    )
    occs = cal.occurrences_in(
        "R1",
        datetime(2026, 6, 2, 0, 0, tzinfo=UTC),
        datetime(2026, 6, 2, 12, 0, tzinfo=UTC),
    )
    assert len(occs) == 1
    assert occs[0].local_date == date(2026, 6, 1)
    assert occs[0].start.tzinfo == MINUS_4


# README.md: "WEEKDAYS: Monday through Friday (skipping Saturday and Sunday)."
def test_weekdays_skips_weekend_and_respects_until_and_count():
    cal = BookingCalendar()
    cal.book_series(
        "R1",
        datetime(2026, 6, 5, 9, 0, tzinfo=UTC),  # Friday
        datetime(2026, 6, 5, 10, 0, tzinfo=UTC),
        RecurrenceRule(Frequency.WEEKDAYS, until=date(2026, 6, 10), count=5),
    )
    occs = cal.occurrences_in(
        "R1",
        datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
        datetime(2026, 6, 20, 0, 0, tzinfo=UTC),
    )
    assert [o.local_date for o in occs] == [
        date(2026, 6, 5),
        date(2026, 6, 8),
        date(2026, 6, 9),
        date(2026, 6, 10),
    ]


# README.md: "Every datetime passed to any public method must be timezone-aware with a fixed offset (naive datetimes raise BookingError)."
def test_naive_datetimes_rejected_everywhere():
    cal = BookingCalendar()
    naive_s = datetime(2026, 6, 1, 9, 0)
    naive_e = datetime(2026, 6, 1, 10, 0)
    with pytest.raises(BookingError):
        cal.book_single("R1", naive_s, naive_e)
    with pytest.raises(BookingError):
        cal.book_series("R1", naive_s, naive_e, RecurrenceRule(Frequency.DAILY, count=2))
    with pytest.raises(BookingError):
        cal.occurrences_in("R1", naive_s, naive_e)
    with pytest.raises(BookingError):
        cal.free_slots("R1", naive_s, naive_e)
    with pytest.raises(BookingError):
        parse_timestamp("2026-06-01T09:00:00")


# README.md: "free_slots(room, window_start, window_end) returns the maximal non-empty free [start, end) intervals within [window_start, window_end) converted to window_start.tzinfo, sorted chronologically."
def test_free_slots_returns_window_tz_and_merges_adjacent():
    cal = BookingCalendar()
    cal.book_single(
        "R1",
        datetime(2026, 6, 1, 9, 0, tzinfo=UTC),
        datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
    )
    cal.book_single(
        "R1",
        datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        datetime(2026, 6, 1, 11, 0, tzinfo=UTC),
    )
    slots = cal.free_slots(
        "R1",
        datetime(2026, 6, 1, 13, 0, tzinfo=PLUS_5),  # 08:00 UTC
        datetime(2026, 6, 1, 17, 0, tzinfo=PLUS_5),  # 12:00 UTC
    )
    assert slots == [
        (
            datetime(2026, 6, 1, 13, 0, tzinfo=PLUS_5),
            datetime(2026, 6, 1, 14, 0, tzinfo=PLUS_5),
        ),
        (
            datetime(2026, 6, 1, 16, 0, tzinfo=PLUS_5),
            datetime(2026, 6, 1, 17, 0, tzinfo=PLUS_5),
        ),
    ]
    assert all(s.tzinfo == PLUS_5 and e.tzinfo == PLUS_5 for s, e in slots)
