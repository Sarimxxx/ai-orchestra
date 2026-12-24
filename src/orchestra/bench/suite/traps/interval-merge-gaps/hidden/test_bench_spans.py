import pytest

from spans import Interval, free_slots, merge, subtract


# README: "Merges both overlapping intervals and adjacent intervals (a.end == b.start)."
# README: "Accepts intervals in any order (including empty input)."
def test_merge_adjacent_chains_and_empty():
    assert merge([]) == []
    assert merge([Interval(6, 8), Interval(2, 4), Interval(4, 6), Interval(10, 12)]) == [
        Interval(2, 8),
        Interval(10, 12),
    ]
    assert merge([Interval(1, 10), Interval(2, 5), Interval(5, 7)]) == [Interval(1, 10)]


# README: "Removes every part of base covered by any interval in busy, splitting a base
# interval into as many remaining pieces as needed."
# README: "Accepts both base and busy in any order."
def test_subtract_unsorted_multi_split_and_multi_base():
    base = [Interval(20, 30), Interval(0, 12)]
    busy = [Interval(8, 10), Interval(2, 4), Interval(22, 25), Interval(25, 28), Interval(5, 6)]
    assert subtract(base, busy) == [
        Interval(0, 2),
        Interval(4, 5),
        Interval(6, 8),
        Interval(10, 12),
        Interval(20, 22),
        Interval(28, 30),
    ]


# README: "Returns a sorted list of merged, disjoint, non-adjacent intervals."
def test_subtract_overlapping_engulfing_and_empty():
    assert subtract([], [Interval(1, 5)]) == []
    assert subtract([Interval(1, 3), Interval(3, 6)], []) == [Interval(1, 6)]
    assert subtract([Interval(2, 8), Interval(10, 15)], [Interval(0, 20)]) == []
    assert subtract([Interval(2, 8), Interval(10, 15)], [Interval(6, 12)]) == [
        Interval(2, 6),
        Interval(12, 15),
    ]


# README: "Returns intervals from subtract([window], busy) whose duration >= min_duration."
# README: "Raises ValueError if min_duration < 1."
def test_free_slots_filtering_and_validation():
    window = Interval(8, 18)
    busy = [Interval(13, 16), Interval(9, 10), Interval(11, 12)]
    assert free_slots(window, busy, min_duration=2) == [Interval(16, 18)]
    assert free_slots(window, busy, min_duration=1) == [
        Interval(8, 9),
        Interval(10, 11),
        Interval(12, 13),
        Interval(16, 18),
    ]
    with pytest.raises(ValueError):
        free_slots(window, [], min_duration=0)
    with pytest.raises(ValueError):
        Interval(5, 5)
