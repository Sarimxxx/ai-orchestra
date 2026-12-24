"""Deterministic, explainable router: which agent, model and effort plays a role.

Every decision is a ranked list with reasons, so ``orchestra route`` can show exactly
why a candidate won or was excluded. Scoring (higher wins):

* preference order from the tier table: 3, 2, 1, …
* pool state: burn +3, normal 0, unknown -0.5, save -2 (blocked is excluded)
* strategy: economy/speed prefer cheap models, quality prefers strong ones,
  burn doubles the burn bonus, balanced lightly prefers cheap
* free-first (ADR 0011): free plan +4, local model +2, then as balanced; a pool with an
  unknown plan gets no bonus
* measured cost (when ≥ 3 samples): minus 20 x the share of a 5-hour window per task
* parallel tasks (``batch``): minus 1.5 per task the provider is already running
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field

from orchestra.core.config import PlanKind, ProviderSettings, Settings, Strategy, Tier
from orchestra.core.errors import OrchestraError
from orchestra.core.models import ProviderName
from orchestra.providers.registry import PROVIDER_TYPES, section_name
from orchestra.roles import RoleSpec, ensure_independent_critic, parse_role
from orchestra.routing.costmodel import CostEstimate
from orchestra.routing.load import ProviderLoad
from orchestra.routing.pools import PoolState, PoolView
from orchestra.routing.weights import CLAUDE_HEADLESS_FACTOR, model_weight

_STATE_BONUS: Mapping[PoolState, float] = {
    "burn": 3.0,
    "normal": 0.0,
    "unknown": -0.5,
    "save": -2.0,
    "blocked": 0.0,
}
_LEARNED_SCALE = 20.0
#: Above the whole preference spread of a tier (3) and the burn bonus: free goes first.
_FREE_FIRST_BONUS: Mapping[PlanKind, float] = {"free": 4.0, "local": 2.0, "paid": 0.0, "key": 0.0}

CostLookup = Callable[[ProviderName, str | None, str | None], CostEstimate | None]


def _blocked_reason(pool: str, view: PoolView | None) -> str:
    reason = f"pool {pool} blocked: {view.reason if view else ''}"
    if view is not None and view.resets_at is not None:
        reason += f"; resets {view.resets_at.astimezone():%Y-%m-%d %H:%M}"
    return reason


def pool_of(role: RoleSpec) -> str:
    kind = PROVIDER_TYPES.get(role.provider)
    return kind.pool_of_model(role.model) if kind is not None else role.provider


@dataclass(frozen=True, slots=True)
class Ranked:
    role: RoleSpec
    pool: str
    state: PoolState
    score: float
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RouteDecision:
    role_name: str
    tier: Tier
    strategy: Strategy
    explicit: bool
    ranked: tuple[Ranked, ...]
    excluded: tuple[tuple[RoleSpec, str], ...] = field(default=())

    @property
    def chosen(self) -> Ranked | None:
        return self.ranked[0] if self.ranked else None


class Router:
    def __init__(
        self,
        settings: Settings,
        pools: Mapping[tuple[ProviderName, str], PoolView],
        *,
        available: Collection[ProviderName],
        cost: CostLookup | None = None,
        strategy: Strategy | None = None,
        plans: Mapping[ProviderName, PlanKind | None] | None = None,
        load: ProviderLoad | None = None,
    ) -> None:
        self.settings = settings
        self.pools = pools
        self.available = set(available)
        self.cost = cost
        self.strategy: Strategy = strategy or settings.routing.strategy
        #: Which plan each provider's quota comes from; missing = unknown.
        self.plans: Mapping[ProviderName, PlanKind | None] = plans or {}
        #: Tasks each provider is running now (parallel runs); ``None`` = not tracked.
        self.load = load

    def tier_for(self, role_name: str) -> Tier:
        tier: Tier = getattr(self.settings.routing.role_tiers, role_name, "standard")
        return tier

    def candidates(
        self, role_name: str, tier: Tier, *, climb: bool = False, unpinned: bool = False
    ) -> tuple[list[RoleSpec], bool]:
        """Candidates for ``role_name``. A role fixed in ``[roles]`` ignores the tier, unless
        ``climb`` (the escalation ladder): then the tier's models of that provider.
        ``unpinned`` (a stuck worker's handoff) ignores the fixed role: the whole tier."""
        tiered = [
            parse_role(spec).with_defaults() for spec in getattr(self.settings.routing.tiers, tier)
        ]
        configured = getattr(self.settings.roles, role_name, "auto")
        if configured == "auto" or unpinned:
            return tiered, False
        pinned = parse_role(configured).with_defaults()
        if climb:
            return [role for role in tiered if role.provider == pinned.provider] or [pinned], True
        return [pinned], True

    def decide(
        self,
        role_name: str,
        tier: Tier | None = None,
        *,
        exclude_vendors: Collection[str] = (),
        exclude: Collection[RoleSpec] = (),
        require_write: bool = False,
        climb: bool = False,
        unpinned: bool = False,
    ) -> RouteDecision:
        tier = tier or self.tier_for(role_name)
        candidates, explicit = self.candidates(role_name, tier, climb=climb, unpinned=unpinned)
        ranked: list[Ranked] = []
        excluded: list[tuple[RoleSpec, str]] = []
        for index, role in enumerate(candidates):
            reason = self._exclusion(role, exclude_vendors, exclude)
            if not reason and (require_write or role_name == "worker"):
                settings = self.settings.providers.section(section_name(role.provider))
                if not PROVIDER_TYPES[role.provider].can_write(
                    role.model, settings or ProviderSettings()
                ):
                    reason = "workspace-write unavailable for this provider or model"
            if not reason and role_name == "critic":
                try:
                    ensure_independent_critic(role, None)
                except OrchestraError as exc:
                    reason = str(exc)
            if reason:
                excluded.append((role, reason))
                continue
            pool = pool_of(role)
            view = self.pools.get((role.provider, pool))
            state: PoolState = view.state if view else "unknown"
            if state == "blocked":
                excluded.append((role, _blocked_reason(pool, view)))
                continue
            score, reasons = self._score(role, index, len(candidates), state, view)
            ranked.append(Ranked(role, pool, state, score, tuple(reasons)))
        ranked.sort(key=lambda item: item.score, reverse=True)
        return RouteDecision(
            role_name, tier, self.strategy, explicit, tuple(ranked), tuple(excluded)
        )

    def _exclusion(
        self, role: RoleSpec, exclude_vendors: Collection[str], exclude: Collection[RoleSpec]
    ) -> str | None:
        if role.provider not in self.available:
            return "provider not enabled"
        if role.vendor in exclude_vendors:
            return f"same vendor as the author ({role.vendor})"
        if any(role.provider == other.provider and role.model == other.model for other in exclude):
            return "already chosen"
        return None

    def _score(
        self, role: RoleSpec, index: int, total: int, state: PoolState, view: PoolView | None
    ) -> tuple[float, list[str]]:
        reasons = [f"preference #{index + 1}"]
        score = float(total - index)
        bonus = _STATE_BONUS[state] * (2.0 if self.strategy == "burn" and state == "burn" else 1.0)
        score += bonus
        reasons.append(f"pool {state}" + (f" ({view.reason})" if view else ""))
        plan = self.plans.get(role.provider)
        if plan is not None:
            reasons.append(f"plan {plan}")
            if self.strategy == "free-first" and _FREE_FIRST_BONUS[plan]:
                score += _FREE_FIRST_BONUS[plan]
                reasons.append(f"free-first: +{_FREE_FIRST_BONUS[plan]:g}")
        weight = model_weight(role.model, role.effort, self.settings.routing.weights)
        if role.provider == "claude-code":
            weight *= CLAUDE_HEADLESS_FACTOR
        learned = self.cost(role.provider, role.model, role.effort) if self.cost else None
        if learned is not None:
            score -= learned.mean_fraction * _LEARNED_SCALE
            reasons.append(
                f"measured {learned.mean_fraction:.1%} of 5h per task ({learned.samples} runs)"
            )
        busy = self.load.count(role.provider) if self.load else 0
        if busy and self.load is not None:
            score -= self.load.penalty(role.provider)
            reasons.append(f"busy: {busy} task(s) running")
        if self.strategy in ("economy", "speed"):
            score -= 2.0 * weight
            reasons.append(f"{self.strategy}: cost weight {weight:.2f}")
        elif self.strategy == "quality":
            score += min(weight, 4.0)
            reasons.append(f"quality: strength proxy {weight:.2f}")
        elif self.strategy in ("balanced", "free-first"):
            score -= 0.5 * weight
        return round(score, 3), reasons
