from timeparse import UNITS


def test_units_are_ordered():
    assert list(UNITS) == ["d", "h", "m", "s"]
