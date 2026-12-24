"""``orchestra history``: past runs, what they cost and where their work went.

Cost is an estimate: a run's attempts are priced with the learned share of the 5-hour
window that their (provider, model, effort) usually takes (:mod:`routing.costmodel`).
Shares of different vendors' windows are never added together.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from orchestra.core import progress
from orchestra.core.models import AttemptRecord
from orchestra.core.state import RunSummary, StateStore
from orchestra.providers.registry import PROVIDER_TYPES
from orchestra.routing.costmodel import CostModel

#: Attempts refused before a CLI started spend no quota.
_FREE_OUTCOMES = frozenset({"policy"})


def share_text(value: float) -> str:
    """A window share as people read it: ``≈8%``, or ``<1%`` where it would round to 0."""
    return f"≈{value:.0%}" if value >= 0.005 else "<1%"  # below 0.5% it would read 0%


@dataclass(frozen=True, slots=True)
class RunCost:
    """Estimated share of each provider's 5-hour window.

    ``free`` used only free or local models; ``unknown`` has no recorded sample yet.
    """

    by_provider: dict[str, float] = field(default_factory=dict)
    free: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()

    def describe(self) -> str:
        parts = [f"{name} {share_text(value)}" for name, value in sorted(self.by_provider.items())]
        parts += [f"{name} free" for name in self.free]
        parts += [f"{name} ?" for name in self.unknown]
        return ", ".join(parts) or "—"

    def as_json(self) -> dict[str, object]:
        return {
            "window_share": dict(sorted(self.by_provider.items())),
            "free": list(self.free),
            "unknown": list(self.unknown),
        }


@dataclass(frozen=True, slots=True)
class RunDetail:
    summary: RunSummary
    cost: RunCost
    meta: dict[str, str]
    steps: list[tuple[int, str, str, str]]
    attempts: list[AttemptRecord]


def is_free_call(provider: str, model: str | None) -> bool:
    """A call that spends no subscription: a free or local model, or the manual relay."""
    kind = PROVIDER_TYPES.get(provider)
    return kind is not None and (kind.human or kind.is_free_model(model))


def estimate_cost(store: StateStore, attempts: list[AttemptRecord]) -> RunCost:
    """Sum the learned shares (one sample is enough to show an estimate here)."""
    model = CostModel(store)
    shares: dict[str, float] = {}
    free: set[str] = set()
    unknown: set[str] = set()
    for attempt in attempts:
        if attempt.outcome in _FREE_OUTCOMES:
            continue
        if is_free_call(attempt.provider, attempt.model):
            free.add(attempt.provider)
            continue
        estimate = model.estimate(attempt.provider, attempt.model, attempt.effort, min_samples=1)
        if estimate is None:
            unknown.add(attempt.provider)
        else:
            shares[attempt.provider] = shares.get(attempt.provider, 0.0) + estimate.mean_fraction
    priced = set(shares)
    return RunCost(
        shares,
        free=tuple(sorted(free - priced - unknown)),
        unknown=tuple(sorted(unknown - priced)),
    )


def recent(
    store: StateStore, *, limit: int, mode: str | None = None
) -> list[tuple[RunSummary, RunCost]]:
    """Newest runs first; benchmark runs only when ``mode`` asks for them."""
    exclude = None if mode and mode.startswith("bench") else "bench:"
    runs = store.list_runs(limit=limit, mode_prefix=mode, exclude_prefix=exclude)
    return [(run, estimate_cost(store, store.attempts(run.id))) for run in runs]


def detail(store: StateStore, run_id: int) -> RunDetail:
    summary = store.get_run(run_id)
    attempts = store.attempts(run_id)
    return RunDetail(
        summary=summary,
        cost=estimate_cost(store, attempts),
        meta=store.meta(run_id),
        steps=store.steps(run_id),
        attempts=attempts,
    )


def one_line(text: str, width: int) -> str:
    """One clean line (tasks and step details span lines; agents wrote some), cut to
    ``width``: no escape or control characters."""
    return progress.clean(text, width)


def local_time(value: datetime | None) -> str:
    return "—" if value is None else f"{value.astimezone():%Y-%m-%d %H:%M}"


def wall_seconds(run: RunSummary) -> float | None:
    if run.finished_at is None:
        return None
    return max(0.0, (run.finished_at - run.created_at).total_seconds())


def format_seconds(value: float | None) -> str:
    if value is None:
        return "—"
    minutes, seconds = divmod(round(value), 60)
    return f"{minutes}m{seconds:02d}s" if minutes else f"{seconds}s"
