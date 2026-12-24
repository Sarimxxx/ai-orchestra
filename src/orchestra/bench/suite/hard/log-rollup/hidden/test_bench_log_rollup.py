import pytest

from rollup import Bucket, DataPoint, Rollup, RollupError, merge_rollups, window_start


# README.md: "Alignment uses mathematical floor division: window_start(ts, W) = (ts // W) * W (works correctly for negative timestamps, e.g. window_start(-1, 10) == -10)."
def test_negative_timestamp_window_alignment():
    assert window_start(-1, 10) == -10
    assert window_start(-10, 10) == -10
    assert window_start(-11, 10) == -20
    r = Rollup(window_size=10)
    assert r.ingest(DataPoint(-1, 5.0)) is True
    assert r.ingest(DataPoint(-10, 15.0)) is True
    bs = r.buckets()
    assert len(bs) == 1
    assert bs[0].start == -10 and bs[0].end == 0
    assert bs[0].count == 2 and bs[0].mean == 10.0


# README.md: "The window [b_start, b_end) is closed iff b_end <= wm. ... Points targeting an open window (b_end > wm) are accepted even if ts < wm"
def test_open_window_accepts_point_earlier_than_watermark():
    r = Rollup(window_size=10, allowed_lateness=0)
    assert r.ingest(DataPoint(15, 10.0)) is True
    assert r.watermark() == 15
    # Window [10, 20) has end=20 > 15 -> still open!
    assert r.ingest(DataPoint(12, 20.0)) is True
    # Window [0, 10) has end=10 <= 15 -> closed!
    assert r.ingest(DataPoint(9, 99.0)) is False
    assert r.dropped_count == 1
    assert r.max_seen_ts == 15
    bs = r.buckets()
    assert len(bs) == 1
    assert bs[0].start == 10 and bs[0].count == 2 and bs[0].total == 30.0


# README.md: "The window [b_start, b_end) is closed iff b_end <= wm."
def test_exact_boundary_b_end_equals_watermark_is_closed():
    r = Rollup(window_size=10, allowed_lateness=5)
    assert r.ingest(DataPoint(25, 1.0)) is True  # wm = 20
    assert r.watermark() == 20
    # [10, 20): end == 20 == wm -> closed
    assert r.ingest(DataPoint(19, 2.0)) is False
    # [20, 30): end == 30 > 20 -> open
    assert r.ingest(DataPoint(20, 3.0)) is True
    assert r.dropped_count == 1
    # Advance to 30 (wm=25): [20, 30) still has end=30 > 25 -> open even for ts=21 < wm!
    assert r.ingest(DataPoint(30, 4.0)) is True
    assert r.ingest(DataPoint(21, 5.0)) is True
    assert r.dropped_count == 1


# README.md: "A data point must have integer ts (not bool) and finite numeric value (not bool, NaN, or Inf); else raise RollupError."
def test_rejects_invalid_points_and_config():
    r = Rollup(10)
    for bad in [
        DataPoint(True, 1.0),
        DataPoint(1, True),
        DataPoint(1, float("nan")),
        DataPoint(1, float("inf")),
        DataPoint(1, float("-inf")),
    ]:
        with pytest.raises(RollupError):
            r.ingest(bad)
    for bad_w in (0, -5, True):
        with pytest.raises(RollupError):
            Rollup(bad_w)
    with pytest.raises(RollupError):
        Rollup(10, allowed_lateness=-1)


# README.md: "If end is given, align it up to the next multiple of W (end if end % W == 0, else window_start(end, W) + W)."
# README.md: "missing windows become empty Bucket(s, s + W, count=0, total=0.0, minimum=None, maximum=None, mean=None)."
def test_fill_empty_with_unaligned_bounds():
    r = Rollup(window_size=10)
    r.ingest(DataPoint(12, 5.0))
    r.ingest(DataPoint(35, 15.0))
    bs = r.buckets(start=3, end=42, fill_empty=True)
    assert [b.start for b in bs] == [0, 10, 20, 30, 40]
    assert bs[0] == Bucket(0, 10, 0, 0.0, None, None, None)
    assert bs[2] == Bucket(20, 30, 0, 0.0, None, None, None)
    assert bs[4] == Bucket(40, 50, 0, 0.0, None, None, None)
    assert bs[1].total == 5.0 and bs[3].total == 15.0
    # Unaligned end without fill_empty also aligns up to include bucket [40, 50)
    r.ingest(DataPoint(45, 25.0))
    bs_nofill = r.buckets(start=3, end=42, fill_empty=False)
    assert [b.start for b in bs_nofill] == [10, 30, 40]
    # Exact multiple end=40 excludes bucket [40, 50)
    bs_exact = r.buckets(start=10, end=40, fill_empty=False)
    assert [b.start for b in bs_exact] == [10, 30]


# README.md: "If no buckets exist and either bound is omitted, return []."
def test_empty_rollup_fill_empty():
    r = Rollup(10)
    assert r.buckets(fill_empty=True) == []
    assert r.buckets(start=0, fill_empty=True) == []
    assert r.buckets(start=0, end=20, fill_empty=True) == [
        Bucket(0, 10, 0, 0.0, None, None, None),
        Bucket(10, 20, 0, 0.0, None, None, None),
    ]


# README.md: "mean = total / count (exact weighted mean, never the unweighted midpoint of two means)"
# README.md: "minimum = min(left.minimum, right.minimum) ... maximum = max(left.maximum, right.maximum)"
def test_merge_computes_exact_weighted_mean_and_min_max():
    left = Rollup(10, allowed_lateness=2)
    right = Rollup(10, allowed_lateness=2)
    left.ingest(DataPoint(1, 10.0))
    left.ingest(DataPoint(2, 10.0))
    left.ingest(DataPoint(3, 10.0))
    right.ingest(DataPoint(4, 50.0))

    merged = merge_rollups(left, right)
    b = merged.buckets()[0]
    assert b.count == 4
    assert b.total == 80.0
    assert b.mean == 20.0  # unweighted midpoint would be 30.0
    assert b.minimum == 10.0
    assert b.maximum == 50.0

    # Reverse operand order must give identical min/max (catches left.min/right.max bug)
    merged_rev = merge_rollups(right, left)
    br = merged_rev.buckets()[0]
    assert (br.count, br.total, br.mean, br.minimum, br.maximum) == (4, 80.0, 20.0, 10.0, 50.0)


# README.md: "merge_rollups(left, right) returns a new Rollup without mutating either input: ... Every bucket present in either shard is preserved in the merged rollup (even if its window would now be closed under the combined max_seen_ts)."
def test_merge_preserves_old_buckets_dropped_count_and_does_not_mutate_inputs():
    left = Rollup(10, allowed_lateness=0)
    right = Rollup(10, allowed_lateness=0)
    left.ingest(DataPoint(5, 1.0))
    left.ingest(DataPoint(25, 2.0))
    left.ingest(DataPoint(1, 9.0))  # dropped
    right.ingest(DataPoint(5, 3.0))  # accepted on right shard (its own watermark is lower)

    merged = merge_rollups(left, right)
    assert left.buckets()[0].total == 1.0
    assert right.buckets()[0].total == 3.0
    assert merged.dropped_count == 1
    assert merged.max_seen_ts == 25
    assert [b.start for b in merged.buckets()] == [0, 20]
    assert merged.buckets()[0].count == 2 and merged.buckets()[0].total == 4.0
    # Future ingest uses merged max_seen_ts=25 -> [0, 10) is closed
    assert merged.ingest(DataPoint(5, 100.0)) is False
    assert merged.dropped_count == 2


# README.md: "left and right must have equal window_size and equal allowed_lateness; otherwise raise RollupError."
def test_merge_rejects_mismatched_config():
    with pytest.raises(RollupError):
        merge_rollups(Rollup(10, 0), Rollup(20, 0))
    with pytest.raises(RollupError):
        merge_rollups(Rollup(10, 0), Rollup(10, 5))
