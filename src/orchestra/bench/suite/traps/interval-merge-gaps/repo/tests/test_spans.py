from spans import Interval, free_slots, merge, subtract


def test_basic_overlap_and_single_subtract():
    assert merge([Interval(5, 8), Interval(1, 6)]) == [Interval(1, 8)]
    assert subtract([Interval(0, 10)], [Interval(3, 6)]) == [
        Interval(0, 3),
        Interval(6, 10),
    ]
    assert free_slots(Interval(9, 17), [Interval(10, 12)], min_duration=2) == [Interval(12, 17)]


def test_adjacent_and_multi_split():
    assert merge([Interval(1, 3), Interval(3, 5)]) == [Interval(1, 5)]
    assert subtract([Interval(9, 17)], [Interval(12, 13), Interval(10, 11)]) == [
        Interval(9, 10),
        Interval(11, 12),
        Interval(13, 17),
    ]
