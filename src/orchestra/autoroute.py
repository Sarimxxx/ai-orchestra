"""Routing applied to real work: live pool states, ``auto`` roles, failover, cost samples."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from orchestra import service
from orchestra.core.config import PlanKind, Settings, Strategy, Tier
from orchestra.core.errors import NoAgentError
from orchestra.core.models import ProviderName
from orchestra.core.state import StateStore
from orchestra.providers import Provider, TaskRequest, TaskResult
from orchestra.providers.base import Access
from orchestra.providers.registry import PROVIDER_TYPES
from orchestra.roles import RoleSpec
from orchestra.routing.costmodel import CostModel, window_delta
from orchestra.routing.load import ProviderLoad
from orchestra.routing.pools import PoolView
from orchestra.routing.router import Ranked, RouteDecision, Router

#: Errors after which the same task is retried once on the next-best *other* pool.
FAILOVER_ERRORS = frozenset({"quota", "auth", "invalid-output"})


async def pool_views(
    settings: Settings, providers: Mapping[ProviderName, Provider], store: StateStore
) -> dict[tuple[ProviderName, str], PoolView]:
    views: dict[tuple[ProviderName, str], PoolView] = {}
    errors: dict[ProviderName, str] = {}
    for view in await service.collect_quota(providers, store):
        if view.snapshot is None:
            errors[view.provider] = view.error or "no answer"
            continue
        views[(view.provider, view.snapshot.pool)] = service.assess_pool(
            settings, view.snapshot, paid=view.paid
        )
    for name, provider in providers.items():
        # only a CLI that can be asked at any time; Claude's usage file goes stale by itself
        if not provider.direct_quota or provider.settings.allow_paid:
            continue
        for pool in provider.quota_pools or (provider.pool_of_model(None),):
            why = f"{errors.get(name, 'no report')[:200]}; paid usage is off"
            views.setdefault((name, pool), PoolView(name, pool, "blocked", why))
    return views


async def provider_plans(
    providers: Mapping[ProviderName, Provider], *, detect: bool
) -> dict[ProviderName, PlanKind | None]:
    """Configured plans; with ``detect``, also ask each CLI (a zero-cost status call)."""
    machines = {name: p for name, p in providers.items() if not p.human}
    if not detect:
        return {name: p.settings.plan for name, p in machines.items()}
    found = await asyncio.gather(*(service.detected_plan(p) for p in machines.values()))
    return dict(zip(machines, found, strict=True))


async def make_router(
    settings: Settings,
    providers: Mapping[ProviderName, Provider],
    store: StateStore,
    strategy: Strategy | None = None,
    *,
    load: ProviderLoad | None = None,
) -> Router:
    pools = await pool_views(settings, providers, store)
    # Detection costs a few CLI start-ups, so only the strategy that needs it pays for it.
    plans = await provider_plans(
        providers, detect=(strategy or settings.routing.strategy) == "free-first"
    )
    name = service.command_name()
    kind = name if name in ("ask", "council", "review") else "run"
    return Router(
        settings,
        pools,
        available=providers,
        cost=partial(CostModel(store).estimate, kind=kind),
        strategy=strategy,
        plans=plans,
        load=load,
    )


def no_agent(decision: RouteDecision) -> NoAgentError:
    parked = any("blocked" in why for _, why in decision.excluded)
    return NoAgentError(explain_empty(decision), parked=parked)


def explain_empty(decision: RouteDecision) -> str:
    reasons = "; ".join(f"{role}: {why}" for role, why in decision.excluded) or "no candidates"
    message = f"no agent available for role {decision.role_name!r} ({reasons})"
    if any("blocked" in why and "quota unavailable" not in why for _, why in decision.excluded):
        # ADR 0002: an exhausted pool is parked until it resets, never topped up.
        message += "; try again after the reset (paid overflow is never used)"
    return message


# ----------------------------------------------------------------- cost samples
@dataclass(frozen=True, slots=True)
class AutoRun:
    result: TaskResult
    decision: RouteDecision
    attempts: tuple[Ranked, ...]
    cost_sample: float | None = None


async def run_routed(
    settings: Settings,
    providers: Mapping[ProviderName, Provider],
    store: StateStore,
    *,
    prompt: str,
    cwd: Path,
    role_name: str,
    tier: Tier | None = None,
    access: Access = "read-only",
    timeout_s: float | None = None,
    strategy: Strategy | None = None,
) -> AutoRun:
    """Route one task, run it, fail over once to another pool on quota/auth errors."""
    router = await make_router(settings, providers, store, strategy)
    decision = router.decide(role_name, tier, require_write=access == "workspace-write")
    if decision.chosen is None:
        raise no_agent(decision)
    run_id = store.start_run(f"ask:{role_name}")
    record = service.make_recorder(store, run_id)
    attempts: list[Ranked] = []
    tried_pools: set[tuple[ProviderName, str]] = set()
    result: TaskResult | None = None
    sample: float | None = None
    try:
        for choice in decision.ranked:
            if (choice.role.provider, choice.pool) in tried_pools:
                continue
            if len(attempts) == 2:
                break
            provider = providers[choice.role.provider]
            before = (
                next((s for s in store.latest_quota(provider.name) if s.pool == choice.pool), None)
                if settings.routing.measure_cost and service.command_name() is None
                else None
            )
            request = TaskRequest(
                prompt=prompt,
                cwd=cwd,
                model=choice.role.model,
                effort=choice.role.effort,
                access=access,
                timeout_s=timeout_s,
            )
            result = await provider.run(request)
            record(role_name, provider, request, result)
            attempts.append(choice)
            tried_pools.add((choice.role.provider, choice.pool))
            if before is not None and result.ok and provider.name == "codex":
                # Standalone library calls return a measured sample immediately. CLI
                # commands instead learn from the next observation, including agy usage.
                [view] = await service.collect_quota({provider.name: provider}, store)
                after = view.snapshot
                if (
                    view.fresh
                    and after is not None
                    and store.isolated_attempts(
                        provider.name, before.observed_at, after.observed_at
                    )
                ):
                    sample = window_delta(before, after)
            if result.ok or result.error not in FAILOVER_ERRORS:
                break
    except asyncio.CancelledError:  # a host cancelled the operation: say so in history
        store.finish_run(run_id, "cancelled")
        raise
    except BaseException:
        store.finish_run(run_id, "failed")
        raise
    if result is None:  # pragma: no cover - decision.chosen guarantees one attempt
        raise no_agent(decision)
    store.finish_run(run_id, "done" if result.ok else "failed")
    return AutoRun(result, decision, tuple(attempts), sample)


# ------------------------------------------------------------- role selection
def pick_members(router: Router, size: int) -> list[RoleSpec]:
    """``size`` council members from distinct vendors, best-ranked first."""
    members: list[RoleSpec] = []
    vendors: set[str] = set()
    for _ in range(size):
        decision = router.decide("member", exclude_vendors=vendors)
        if decision.chosen is None:
            break
        members.append(decision.chosen.role)
        vendors.add(decision.chosen.role.vendor)
    if len(members) < 2:
        raise NoAgentError("fewer than two vendors are available for a council")
    return members


def pick_council(router: Router, size: int) -> tuple[list[RoleSpec], list[RoleSpec]]:
    """``size`` members, and who takes the place of one that fails: other vendors again."""
    everyone = pick_members(router, len(PROVIDER_TYPES))
    return everyone[:size], everyone[size:]


def pick_one(
    router: Router, role_name: str, *, exclude_vendors: set[str] | None = None
) -> RoleSpec:
    decision = router.decide(role_name, exclude_vendors=exclude_vendors or set())
    if decision.chosen is None:
        raise no_agent(decision)
    return decision.chosen.role
