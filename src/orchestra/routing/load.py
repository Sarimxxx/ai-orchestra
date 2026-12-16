"""How many tasks each provider is running right now (``batch`` / ``run --parallel``).

Parallel tasks share one subscription per vendor. The router lowers the score of a busy
provider so the next task goes to another vendor when one is about as good, instead of
burning a single 5-hour window and its rate limit with N agents at once.
"""

from __future__ import annotations

import contextlib
from collections import Counter
from collections.abc import Collection, Generator

from orchestra.core.models import ProviderName

#: Score lost per task a provider is already running (a tier preference step is 1).
BUSY_PENALTY = 1.5


class ProviderLoad:
    """Running tasks per provider; one instance is shared by all tasks of a batch."""

    def __init__(self) -> None:
        self._running: Counter[ProviderName] = Counter()

    def count(self, provider: ProviderName) -> int:
        return self._running[provider]

    def penalty(self, provider: ProviderName) -> float:
        return BUSY_PENALTY * self.count(provider)

    @contextlib.contextmanager
    def hold(self, providers: Collection[ProviderName]) -> Generator[None]:
        """Count ``providers`` (each once) as busy for the duration of the block."""
        held = set(providers)
        self._running.update(held)
        try:
            yield
        finally:
            self._running.subtract(held)
            self._running += Counter()  # drop zero counts
