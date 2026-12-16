"""Learned cost per (provider, model, effort): share of the 5-hour window one task uses.

Samples come from zero-cost quota reads before and after a run (Codex app-server, agy
usage) or from Claude's ``rate_limit_event``. An exponentially weighted moving average
favours recent behaviour, because vendors retune quotas without notice.
"""

from __future__ import annotations

from dataclasses import dataclass

from orchestra.core.models import ProviderName, QuotaSnapshot
from orchestra.core.state import StateStore

ALPHA = 0.3
MIN_SAMPLES = 3
_SAME_WINDOW_S = 600.0  # resets_at may jitter a little between reads
_NOISE = 0.005  # sliding-window drift between two reads, as a used fraction


@dataclass(frozen=True, slots=True)
class CostEstimate:
    mean_fraction: float
    samples: int


def window_delta(before: QuotaSnapshot, after: QuotaSnapshot, kind: str = "5h") -> float | None:
    """Used-fraction growth of one window between two reads, if it is the same window."""
    old = next((w for w in before.windows if w.kind == kind), None)
    new = next((w for w in after.windows if w.kind == kind), None)
    if old is None or new is None or old.used_fraction is None or new.used_fraction is None:
        return None
    if (
        old.resets_at
        and new.resets_at
        and abs((new.resets_at - old.resets_at).total_seconds()) > _SAME_WINDOW_S
    ):
        return None  # the window rolled over in between
    delta = new.used_fraction - old.used_fraction
    if delta >= 0:
        return delta
    # Antigravity's 5-hour window slides: old usage expires while a task runs, so a cheap
    # task can read as a tiny decrease. That is "≈ free", not a rolled-over window.
    return 0.0 if delta > -_NOISE else None


class CostModel:
    def __init__(self, store: StateStore) -> None:
        self._store = store

    def record(
        self,
        provider: ProviderName,
        model: str | None,
        effort: str | None,
        before: QuotaSnapshot,
        after: QuotaSnapshot,
    ) -> float | None:
        delta = window_delta(before, after)
        if delta is not None:
            self._store.record_cost_sample(provider, model or "", effort or "", after.pool, delta)
        return delta

    def estimate(
        self,
        provider: ProviderName,
        model: str | None,
        effort: str | None,
        *,
        min_samples: int = MIN_SAMPLES,
    ) -> CostEstimate | None:
        """EWMA of the recorded shares; routing waits for :data:`MIN_SAMPLES` of them."""
        samples = self._store.cost_samples(provider, model or "", effort or "")
        if not samples or len(samples) < min_samples:
            return None
        mean = samples[0]
        for value in samples[1:]:
            mean = ALPHA * value + (1 - ALPHA) * mean
        return CostEstimate(mean, len(samples))
