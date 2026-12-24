"""Quota of every pool with the state routing gives it: ``orchestra status``, the window's bars."""

from __future__ import annotations

from dataclasses import dataclass

from orchestra import service
from orchestra.core.config import Settings
from orchestra.routing.pools import PoolView
from orchestra.service import QuotaView


@dataclass(frozen=True, slots=True)
class PoolStatus:
    view: QuotaView
    #: ``None`` when nothing is known about the pool yet (``view.error`` says why).
    state: PoolView | None


async def pools(settings: Settings) -> list[PoolStatus]:
    """Every enabled provider's pools. Reads the CLIs' own quota reports (a few
    seconds), records them and judges each pool with the user's reserves, budgets
    and paid-usage switches, exactly as routing does."""
    providers = service.build_providers(settings)
    with service.open_store(settings) as store:
        views = await service.collect_quota(providers, store)
    return [
        PoolStatus(
            view,
            None
            if view.snapshot is None
            else service.assess_pool(settings, view.snapshot, paid=view.paid),
        )
        for view in views
    ]
