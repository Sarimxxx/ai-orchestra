from rollup import DataPoint, Rollup, merge_rollups


def test_basic_ingest_and_buckets():
    r = Rollup(window_size=10, allowed_lateness=0)
    assert r.ingest(DataPoint(2, 10.0)) is True
    assert r.ingest(DataPoint(7, 20.0)) is True
    assert r.ingest(DataPoint(12, 5.0)) is True
    bs = r.buckets()
    assert len(bs) == 2
    assert bs[0].start == 0 and bs[0].end == 10
    assert bs[0].count == 2 and bs[0].mean == 15.0
    assert bs[1].start == 10 and bs[1].total == 5.0


def test_merge_equal_counts():
    a = Rollup(10)
    b = Rollup(10)
    a.ingest(DataPoint(1, 10.0))
    b.ingest(DataPoint(2, 20.0))
    m = merge_rollups(a, b)
    assert m.buckets()[0].mean == 15.0
