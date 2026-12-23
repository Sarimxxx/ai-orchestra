"""Turn quota snapshots into a decision-ready state per pool.

| state     | meaning                                                              |
|-----------|----------------------------------------------------------------------|
| burn      | the weekly window resets soon with quota left: use it or lose it     |
| normal    | nothing special                                                      |
| save      | a window is getting full or the week is being spent faster than time |
| blocked   | a window is (nearly) exhausted, a reserve is reached, or the account |
|           | could overflow into paid credits while paid usage is off             |
| unknown   | no data yet — usable, but ranked a little lower                      |
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from orchestra.core.config import Routing
from orchestra.core.models import ProviderName, QuotaSnapshot, QuotaWindow

PoolState = Literal["burn", "normal", "save", "blocked", "unknown"]
WEEK = timedelta(days=7)
_PACE_MARGIN = 0.25


@dataclass(frozen=True, slots=True)
class PoolView:
    provider: ProviderName
    pool: str
    state: PoolState
    reason: str
    used_5h: float | None = None
    used_week: float | None = None
    resets_at: datetime | None = None


def _window(snapshot: QuotaSnapshot, kind: str) -> QuotaWindow | None:
    return next((w for w in snapshot.windows if w.kind == kind), None)


def assess(  # noqa: PLR0911 - one return per state reads best
    provider: ProviderName,
    pool: str,
    snapshot: QuotaSnapshot | None,
    routing: Routing,
    *,
    reserve: float = 0.0,
    budget: float | None = None,
    allow_paid: bool = False,
    paid: Sequence[str] = (),
    now: datetime | None = None,
) -> PoolView:
    """Classify one pool.

    ``reserve`` keeps that share of the 5-hour window untouched; ``budget`` is the share of
    *every* window the orchestrator may use (``[providers.<name>] budget``). ``paid`` are
    the CLI's signs that the account can overflow into paid credits; they block the pool
    unless ``allow_paid``. With ``allow_paid`` an exhausted window does not block either:
    the CLI's own paid overflow takes over (the user's budget and reserve still apply).
    """
    now = now or datetime.now(UTC)
    if paid and not allow_paid:
        return PoolView(
            provider,
            pool,
            "blocked",
            f"{'; '.join(paid)} — paid usage is off (allow_paid = true turns it on)",
        )
    if snapshot is None:
        return PoolView(provider, pool, "unknown", "no quota data yet")
    five, week = (_rolled_over(_window(snapshot, kind), now) for kind in ("5h", "weekly"))
    used_5h = five.used_fraction if five else None
    used_week = week.used_fraction if week else None
    base = {"used_5h": used_5h, "used_week": used_week}

    def view(state: PoolState, reason: str, resets: datetime | None = None) -> PoolView:
        return PoolView(provider, pool, state, reason, resets_at=resets, **base)

    # Windows of other lengths (a free plan's daily limit, say) can block a pool too.
    others = [
        window
        for window in (_rolled_over(w, now) for w in snapshot.windows if w.kind == "other")
        if window is not None
    ]
    windows = (("5-hour", five), ("weekly", week), *(("other", w) for w in others))
    reserved = reserve > 0 and used_5h is not None and used_5h >= 1.0 - reserve
    full = _exhausted(routing, budget, allow_paid, windows)
    if full and (full[0] == "blocked" or not reserved):  # paid usage does not lift the reserve
        return view(*full)
    if reserved and used_5h is not None:
        resets = five.resets_at if five else None
        return view(
            "blocked", f"5-hour window {used_5h:.0%} used; {reserve:.0%} kept for you", resets
        )
    if used_5h is None and used_week is None:
        return view("unknown", "windows not reported")
    if week and used_week is not None and week.resets_at is not None:
        left = week.resets_at - now
        if timedelta(0) < left <= timedelta(hours=routing.burn_hours) and used_week <= 0.7:
            return view(
                "burn",
                f"weekly window resets in {_hours(left)} with {1 - used_week:.0%} left",
                week.resets_at,
            )
        elapsed = 1.0 - min(max(left / WEEK, 0.0), 1.0)
        if used_week > elapsed + _PACE_MARGIN:
            return view("save", f"week {used_week:.0%} used but only {elapsed:.0%} elapsed")
    for label, used in (("5-hour", used_5h), ("weekly", used_week)):
        if used is not None and used >= routing.save_at:
            return view("save", f"{label} window {used:.0%} used")
    return view("normal", "plenty left")


def _exhausted(
    routing: Routing,
    budget: float | None,
    allow_paid: bool,
    windows: Sequence[tuple[str, QuotaWindow | None]],
) -> tuple[PoolState, str, datetime | None] | None:
    """The state of a pool with a (nearly) exhausted window, or ``None``.

    The user's budget is checked on its own, before anything else, so neither paid usage
    nor any ``block_at`` value can lift it."""
    used = [(label, w) for label, w in windows if w is not None and w.used_fraction is not None]
    if budget is not None:
        for label, window in used:
            if window.used_fraction is not None and window.used_fraction >= budget:
                reason = f"{label} window {window.used_fraction:.0%} used; budget {budget:.0%}"
                return "blocked", reason, window.resets_at
    for label, window in used:
        if window.used_fraction is not None and window.used_fraction >= routing.block_at:
            reason = f"{label} window {window.used_fraction:.0%} used"
            if allow_paid:
                return "save", f"{reason}; paid usage allowed", window.resets_at
            return "blocked", reason, window.resets_at
    return None


def _rolled_over(window: QuotaWindow | None, now: datetime) -> QuotaWindow | None:
    """A cached window whose reset time has passed is a fresh, empty window."""
    if window is None or window.resets_at is None or window.resets_at > now:
        return window
    return QuotaWindow(kind=window.kind, used_fraction=0.0, resets_at=None)


def _hours(delta: timedelta) -> str:
    return f"{delta.total_seconds() / 3600:.0f}h"
