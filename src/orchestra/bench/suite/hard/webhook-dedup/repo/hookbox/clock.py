"""Deterministic manual clock."""

from __future__ import annotations


class ManualClock:
    """A clock controlled explicitly by callers and tests."""

    def __init__(self, start: float = 0.0) -> None:
        self._now = float(start)

    @property
    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> float:
        """Advance the clock forward by a non-negative duration."""
        if seconds < 0:
            raise ValueError("cannot advance clock backwards")
        self._now += float(seconds)
        return self._now

    def set(self, timestamp: float) -> float:
        """Set the clock to ``timestamp`` (must not move backwards)."""
        if timestamp < self._now:
            raise ValueError("cannot move clock backwards")
        self._now = float(timestamp)
        return self._now
