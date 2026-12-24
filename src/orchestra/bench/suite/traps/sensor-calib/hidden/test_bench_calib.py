import pytest

from sensorcal import RunningStats, accurate_mean, calibrate


# README: "Compute (x + offset) * scale for each reading x using exact decimal arithmetic
# with no intermediate rounding."
# README: "Round once at the end to decimals decimal places using round half up (away from zero)"
def test_calibrate_exact_decimal_and_half_up():
    assert calibrate([1.004, 2.674, -1.004], offset=0.004, scale=3.0, decimals=2) == [
        3.02,
        8.03,
        -3.0,
    ]
    assert calibrate([2.675, -1.005, 0.005, -0.005], offset=0.0, scale=1.0, decimals=2) == [
        2.68,
        -1.01,
        0.01,
        -0.01,
    ]
    assert calibrate([1.2, 2.5, -2.5], offset=0.0, scale=1.0, decimals=0) == [1.0, 3.0, -3.0]
    with pytest.raises(ValueError):
        calibrate([1.0], offset=0.0, scale=1.0, decimals=-1)


# README: "Must stay accurate when readings share a large constant offset
# (for example 1e9 + [1.0, 2.0, 3.0] has sample variance 1.0)."
def test_running_stats_large_offset():
    stats = RunningStats()
    for x in (1e9 + 1.0, 1e9 + 2.0, 1e9 + 3.0):
        stats.add(x)
    assert stats.count == 3
    assert stats.mean == pytest.approx(1e9 + 2.0, abs=1e-9)
    assert stats.sample_variance == pytest.approx(1.0, abs=1e-9)


# README: "merge(other: RunningStats) -> RunningStats — returns a new RunningStats combining
# self and other without mutating either, keeping the same numerical accuracy."
def test_running_stats_merge_and_errors():
    left = RunningStats()
    right = RunningStats()
    for x in (1e9 + 1.0, 1e9 + 2.0):
        left.add(x)
    for x in (1e9 + 3.0, 1e9 + 4.0):
        right.add(x)
    merged = left.merge(right)
    assert left.count == 2
    assert right.count == 2
    assert merged.count == 4
    assert merged.mean == pytest.approx(1e9 + 2.5, abs=1e-9)
    assert merged.sample_variance == pytest.approx(5.0 / 3.0, abs=1e-9)

    empty = RunningStats()
    with pytest.raises(ValueError):
        _ = empty.mean
    empty.add(42.0)
    with pytest.raises(ValueError):
        _ = empty.sample_variance


# README: "Uses compensated summation (math.fsum) so small values added alongside large ones
# are not lost."
def test_accurate_mean_preserves_small_terms():
    values = [1e12] + [0.1] * 1000 + [-1e12]
    assert accurate_mean(values) == pytest.approx(100.0 / len(values), abs=1e-9)
    with pytest.raises(ValueError):
        accurate_mean([])
