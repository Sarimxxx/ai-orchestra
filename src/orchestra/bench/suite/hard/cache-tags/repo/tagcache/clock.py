"""Manual deterministic clock for TTL expiration."""

from __future__ import annotations

import math


class ManualClock:
    def __init__(self, now: float = 0.0) -> None:
        self._now = float(now)

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> float:
        if isinstance(seconds, bool) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError("seconds must be a finite non-negative number")
        self._now += float(seconds)
        return self._now
