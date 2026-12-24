"""Sensor calibration and summary statistics. See README.md."""

from sensorcal.calibrate import calibrate
from sensorcal.series import RunningStats, accurate_mean

__all__ = ["RunningStats", "accurate_mean", "calibrate"]
