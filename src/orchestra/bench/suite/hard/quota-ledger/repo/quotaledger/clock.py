"""Manual integer-second clock."""

from __future__ import annotations


class ManualClock:
    def __init__(self, now: int = 0) -> None:
        self._now = int(now)

    def now(self) -> int:
        return self._now

    def advance(self, seconds: int) -> int:
        if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds < 0:
            raise ValueError("seconds must be a non-negative integer")
        self._now += seconds
        return self._now

    def is_past(self, timestamp: int) -> bool:
        """Return ``True`` when the clock has reached or passed ``timestamp``."""
        return self._now >= timestamp

    def elapsed_since(self, timestamp: int) -> int:
        """Return seconds elapsed since ``timestamp`` (negative if in the future)."""
        return self._now - timestamp

    def remaining_until(self, timestamp: int) -> int:
        """Return non-negative seconds remaining until ``timestamp``."""
        return max(0, timestamp - self._now)

    def snapshot(self) -> int:
        """Return the current integer-second timestamp."""
        return self._now
