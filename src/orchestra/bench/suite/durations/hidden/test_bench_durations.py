from datetime import timedelta

import pytest

from timeparse import format_duration, parse_duration


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("1h30m", 5400), ("90s", 90), ("2d 4h", 187200), (" 1H 5M ", 3900), ("0s", 0),
     ("1d1h1m1s", 90061)],
)
def test_parse(text, seconds):
    assert parse_duration(text) == timedelta(seconds=seconds)


@pytest.mark.parametrize("text", ["", "   ", "1x", "1.5h", "30m1h", "1h1h", "-5m", "h", "5"])
def test_parse_rejects(text):
    with pytest.raises(ValueError):
        parse_duration(text)


@pytest.mark.parametrize(
    ("seconds", "text"), [(5400, "1h30m"), (90061, "1d1h1m1s"), (0, "0s"), (86400, "1d")]
)
def test_format(seconds, text):
    assert format_duration(timedelta(seconds=seconds)) == text


@pytest.mark.parametrize("delta", [timedelta(seconds=-1), timedelta(milliseconds=1500)])
def test_format_rejects(delta):
    with pytest.raises(ValueError):
        format_duration(delta)


def test_round_trip():
    for seconds in (1, 59, 61, 3599, 3601, 86399, 172800):
        delta = timedelta(seconds=seconds)
        assert parse_duration(format_duration(delta)) == delta
