from datetime import UTC, datetime

import pytest

from cronnext import CronError, next_run, upcoming


# README: "a-b/s (values a, a + s, ... up to b, inclusive, s >= 1 and a <= b)"
def test_stepped_range_values():
    base = datetime(2026, 5, 1, 10, 0)
    assert upcoming("10-40/15 10 * * *", base, 4) == [
        datetime(2026, 5, 1, 10, 10),
        datetime(2026, 5, 1, 10, 25),
        datetime(2026, 5, 1, 10, 40),
        datetime(2026, 5, 2, 10, 10),
    ]


# README: "day-of-week | 0-7 | 0 and 7 both mean Sunday, 1 Monday .. 6 Saturday"
def test_sunday_as_seven_and_zero():
    # 2026-05-03 is Sunday.
    sat = datetime(2026, 5, 2, 12, 0)
    assert next_run("30 7 * * 7", sat) == datetime(2026, 5, 3, 7, 30)
    assert next_run("30 7 * * 0", sat) == datetime(2026, 5, 3, 7, 30)


# README: "If both day-of-month and day-of-week are restricted (neither field is a bare *),
# a calendar date matches when either day-of-month or day-of-week matches."
def test_dom_and_dow_posix_or():
    # 2026-05-01 is Friday (dow 5); 2026-05-03 is Sunday (dow 0); 2026-05-10 is Sunday.
    start = datetime(2026, 5, 1, 0, 0)
    assert upcoming("0 6 12 * 7", start, 3) == [
        datetime(2026, 5, 3, 6, 0),
        datetime(2026, 5, 10, 6, 0),
        datetime(2026, 5, 12, 6, 0),
    ]


# README: "starting the search at after.replace(second=0, microsecond=0) + timedelta(minutes=1)"
# README: "Raises CronError if expr is invalid or if no valid date matches within 100 years."
def test_leap_day_and_year_rollover():
    assert next_run("0 0 29 2 *", datetime(2024, 3, 1, 0, 0)) == datetime(2028, 2, 29, 0, 0)
    assert next_run("59 23 31 12 *", datetime(2026, 12, 31, 23, 59)) == datetime(
        2027, 12, 31, 23, 59
    )
    assert next_run("0 12 * * *", datetime(2026, 6, 1, 12, 0, 45, tzinfo=UTC)) == datetime(
        2026, 6, 2, 12, 0, tzinfo=UTC
    )
    with pytest.raises(CronError):
        next_run("0 0 31 2 *", datetime(2026, 1, 1, 0, 0))


# README: "Invalid field counts, non-numeric tokens, empty comma items, steps < 1,
# reversed ranges (a > b), or out-of-range values raise CronError"
@pytest.mark.parametrize(
    "bad_expr",
    [
        "0 0 * *",
        "0 0 * * * *",
        "60 0 * * *",
        "0 24 * * *",
        "0 0 0 * *",
        "0 0 * 13 *",
        "0 0 * * 8",
        "10-5 * * * *",
        "*/0 * * * *",
        "1-10/0 * * * *",
        "1,,2 * * * *",
        "5/2 * * * *",
        "abc * * * *",
    ],
)
def test_invalid_expressions_raise_cron_error(bad_expr):
    with pytest.raises(CronError):
        next_run(bad_expr, datetime(2026, 1, 1, 0, 0))


# README: "upcoming(expr, after, count) -> list[datetime]: returns the next count matching times
# in order (count >= 0; returns [] for count == 0). Raises ValueError if count < 0."
def test_upcoming_zero_and_negative():
    base = datetime(2026, 5, 1, 0, 0)
    assert upcoming("0 9 * * *", base, 0) == []
    with pytest.raises(ValueError):
        upcoming("0 9 * * *", base, -1)
