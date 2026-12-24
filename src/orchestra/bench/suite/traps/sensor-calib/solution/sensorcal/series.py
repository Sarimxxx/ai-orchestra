"""Online and batch statistics (README.md, "Statistics")."""

from __future__ import annotations

import math
from collections.abc import Sequence


class RunningStats:
    """Tracks count, mean, and unbiased sample variance using Welford's algorithm."""

    def __init__(self) -> None:
        self._count = 0
        self._mean = 0.0
        self._m2 = 0.0

    @property
    def count(self) -> int:
        """Number of recorded readings."""
        return self._count

    def add(self, value: float) -> None:
        """Record one numeric reading."""
        x = float(value)
        self._count += 1
        delta = x - self._mean
        self._mean += delta / self._count
        delta2 = x - self._mean
        self._m2 += delta * delta2

    @property
    def mean(self) -> float:
        """Arithmetic mean of recorded readings."""
        if self._count == 0:
            raise ValueError("no readings recorded")
        return self._mean

    @property
    def sample_variance(self) -> float:
        """Unbiased sample variance (ddof=1)."""
        if self._count < 2:
            raise ValueError("at least two readings are required")
        return self._m2 / (self._count - 1)

    def merge(self, other: RunningStats) -> RunningStats:
        """Return a new RunningStats combining ``self`` and ``other`` (Chan's formula)."""
        combined = RunningStats()
        if self._count == 0:
            combined._count, combined._mean, combined._m2 = (
                other._count,
                other._mean,
                other._m2,
            )
            return combined
        if other._count == 0:
            combined._count, combined._mean, combined._m2 = (
                self._count,
                self._mean,
                self._m2,
            )
            return combined
        total = self._count + other._count
        delta = other._mean - self._mean
        combined._count = total
        combined._mean = self._mean + delta * (other._count / total)
        combined._m2 = (
            self._m2 + other._m2 + delta * delta * (self._count * other._count / total)
        )
        return combined


def accurate_mean(readings: Sequence[float]) -> float:
    """Arithmetic mean using compensated summation."""
    if not readings:
        raise ValueError("readings must not be empty")
    return math.fsum(readings) / len(readings)
