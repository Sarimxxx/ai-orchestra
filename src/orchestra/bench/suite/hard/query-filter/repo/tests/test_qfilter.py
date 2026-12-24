from qfilter import filter_records, matches


def test_simple_equality_and_filter():
    rows = [{"a": 1, "name": "ann"}, {"a": 2, "name": "bob"}]
    assert matches("a = 1", rows[0]) is True
    assert matches("a = 1", rows[1]) is False
    assert filter_records('name = "bob"', rows) == [rows[1]]


def test_basic_is_null():
    assert matches("x IS NULL", {}) is True
    assert matches("x IS NOT NULL", {"x": 1}) is True
