"""Online and batch statistics (README.md, "Statistics")."""

from __future__ import annotations

from collections.abc import Sequence


class RunningStats:
    """Tracks count, mean, and unbiased sample variance for streaming readings."""

    def __init__(self) -> None:
        self._count = 0
        self._sum = 0.0
        self._sum_sq = 0.0

    @property
    def count(self) -> int:
        """Number of recorded readings."""
        return self._count

    def add(self, value: float) -> None:
        """Record one numeric reading."""
        x = float(value)
        self._count += 1
        self._sum += x
        self._sum_sq += x * x

    @property
    def mean(self) -> float:
        """Arithmetic mean of recorded readings."""
        if self._count == 0:
            raise ValueError("no readings recorded")
        return self._sum / self._count

    @property
    def sample_variance(self) -> float:
        """Unbiased sample variance (ddof=1)."""
        if self._count < 2:
            raise ValueError("at least two readings are required")
        return (self._sum_sq - (self._sum * self._sum) / self._count) / (self._count - 1)

    def merge(self, other: RunningStats) -> RunningStats:
        """Return a new RunningStats combining ``self`` and ``other``."""
        combined = RunningStats()
        combined._count = self._count + other._count
        combined._sum = self._sum + other._sum
        combined._sum_sq = self._sum_sq + other._sum_sq
        return combined


def accurate_mean(readings: Sequence[float]) -> float:
    """Arithmetic mean of a non-empty sequence of readings."""
    if not readings:
        raise ValueError("readings must not be empty")
    return sum(readings) / len(readings)
