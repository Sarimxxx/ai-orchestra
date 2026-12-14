import time
from collections.abc import Callable


class FixedWindow:
    """At most ``limit`` calls per ``period`` seconds, counted in fixed windows."""

    def __init__(
        self, limit: int, period: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if limit < 1 or period <= 0:
            raise ValueError("limit and period must be positive")
        self.limit = limit
        self.period = period
        self.clock = clock
        self._window = int(clock() // period)
        self._count = 0

    def try_acquire(self) -> bool:
        window = int(self.clock() // self.period)
        if window != self._window:
            self._window, self._count = window, 0
        if self._count >= self.limit:
            return False
        self._count += 1
        return True
