from datetime import datetime

from cronnext import next_run, upcoming


def test_basic_schedules():
    base = datetime(2026, 3, 10, 14, 30)
    assert next_run("0 15 * * *", base) == datetime(2026, 3, 10, 15, 0)
    assert next_run("*/15 * * * *", base) == datetime(2026, 3, 10, 14, 45)
    assert upcoming("0 9 * * *", base, 2) == [
        datetime(2026, 3, 11, 9, 0),
        datetime(2026, 3, 12, 9, 0),
    ]


def test_stepped_range_and_posix_day_rules():
    assert next_run("5-35/15 9 * * *", datetime(2026, 4, 1, 9, 10)) == datetime(
        2026, 4, 1, 9, 20
    )
    assert next_run("0 8 15 * 1", datetime(2026, 4, 1, 0, 0)) == datetime(2026, 4, 6, 8, 0)
    assert next_run("0 0 29 2 *", datetime(2025, 1, 1, 0, 0)) == datetime(2028, 2, 29, 0, 0)
