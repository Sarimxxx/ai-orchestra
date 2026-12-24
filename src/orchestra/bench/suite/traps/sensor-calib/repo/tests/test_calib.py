import pytest

from sensorcal import RunningStats, accurate_mean, calibrate


def test_calibrate_basic_and_chained():
    values = calibrate([1.004, 2.674, -1.004], offset=0.004, scale=3.0, decimals=2)
    assert values == pytest.approx([3.02, 8.03, -3.00], abs=1e-6)


def test_calibrate_half_up_ties():
    values = calibrate([2.675, -1.005], offset=0.0, scale=1.0, decimals=2)
    assert values == pytest.approx([2.68, -1.01], abs=1e-6)


def test_stats_small_values():
    stats = RunningStats()
    for x in (2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0):
        stats.add(x)
    assert stats.mean == pytest.approx(5.0, abs=1e-9)
    assert stats.sample_variance == pytest.approx(32.0 / 7.0, abs=1e-9)
    assert accurate_mean([1.0, 2.0, 3.0, 4.0]) == pytest.approx(2.5, abs=1e-9)
