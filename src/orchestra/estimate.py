"""``--estimate``: which agents a command would call and what share of each 5-hour window
that is likely to take, before anything runs.

Per-call shares are the learned averages of :mod:`routing.costmodel` (one sample is
enough to show one). Calls are counted as a range: a run may need repair rounds, a
critic may only run on failure, an ``ask`` may fail over once to another pool.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from orchestra import autoroute
from orchestra.core.config import ModeSpec, Verify
from orchestra.core.models import ProviderName
from orchestra.core.state import StateStore
from orchestra.history import is_free_call, share_text
from orchestra.roles import RoleSpec
from orchestra.routing.costmodel import CostModel
from orchestra.routing.pools import PoolView
from orchestra.routing.router import Router, pool_of

NOT_COUNTED = "Not counted: a second try or another agent after a failure."
#: Steps in which the worker edits files; each is one worker call.
WORKER_STEPS = ("repro", "implement", "tests", "docs")


@dataclass(frozen=True, slots=True)
class Call:
    """``low``-``high`` calls of one role."""

    label: str
    role: RoleSpec
    low: int
    high: int


@dataclass(frozen=True, slots=True)
class Line:
    call: Call
    pool: str
    per_call: float | None
    samples: int
    free: bool

    @property
    def calls(self) -> str:
        low, high = self.call.low, self.call.high
        return str(low) if low == high else f"{low}-{high}"

    @property
    def cost(self) -> str:
        if self.free:
            return "free"
        if self.per_call is None:
            return "? (no sample yet)"
        plural = "s" if self.samples != 1 else ""
        return f"{share_text(self.per_call)}/call ({self.samples} sample{plural})"


@dataclass(frozen=True, slots=True)
class PoolLine:
    provider: ProviderName
    pool: str
    low: float
    high: float
    unknown: bool  # some calls have no sample: the real total is higher
    free: bool  # every call is free
    used_now: float | None

    @property
    def change(self) -> str:
        if self.free:
            return "free"
        if self.low == self.high == 0 and self.unknown:
            return "+?"
        text = "+" + _span(self.low, self.high)
        return text + " +?" if self.unknown else text

    @property
    def after(self) -> str | None:
        if self.free or self.used_now is None or (self.unknown and self.high == 0):
            return None
        return _span(self.used_now + self.low, self.used_now + self.high)


@dataclass(frozen=True, slots=True)
class Estimate:
    title: str
    lines: list[Line]
    pools: list[PoolLine]
    #: What the numbers leave out (e.g. a possible handoff to another vendor).
    notes: tuple[str, ...] = ()

    def as_json(self) -> dict[str, object]:
        return {
            "title": self.title,
            "calls": [
                {
                    "label": line.call.label,
                    "role": str(line.call.role),
                    "pool": line.pool,
                    "min": line.call.low,
                    "max": line.call.high,
                    "share_per_call": line.per_call,
                    "samples": line.samples,
                    "free": line.free,
                }
                for line in self.lines
            ],
            "pools": [
                {
                    "provider": pool.provider,
                    "pool": pool.pool,
                    "min": pool.low,
                    "max": pool.high,
                    "unknown": pool.unknown,
                    "free": pool.free,
                    "used_now": pool.used_now,
                }
                for pool in self.pools
            ],
            "notes": list(self.notes),
        }


def _span(low: float, high: float) -> str:
    return (
        share_text(low)
        if share_text(low) == share_text(high)
        else (f"{share_text(low)}-{share_text(high).lstrip('≈')}")
    )


def mode_calls(mode: ModeSpec, roles: Mapping[str, RoleSpec], verify: Verify) -> list[Call]:
    """Calls a ``run`` of ``mode`` makes, with the repair rounds as the upper bound."""
    steps = mode.steps
    repairs = verify.max_fixes if ("verify" in steps or "review" in steps) else 0
    calls: list[Call] = []
    if "planner" in roles and "plan" in steps:
        calls.append(Call("planner", roles["planner"], 1, 1))
    if "scout" in roles and "research" in steps:
        calls.append(Call("scout", roles["scout"], 1, 1))
    worker_steps = sum(1 for step in steps if step in WORKER_STEPS)
    if "worker" in roles and worker_steps:
        calls.append(Call("worker", roles["worker"], worker_steps, worker_steps + repairs))
    if "critic" in roles and "review" in steps and verify.critic != "never":
        low = 1 if verify.critic == "always" else 0
        calls.append(Call("critic", roles["critic"], low, 1 + repairs))
    return calls


def branch_calls(
    router: Router,
    mode: ModeSpec,
    worker: RoleSpec,
    label: str,
    *,
    optional: bool = False,
    review: bool = True,
) -> list[Call]:
    """A racer or rung gets the shared plan and never hands off."""
    verify = router.settings.verify
    roles = {"worker": worker}
    if "research" in mode.steps:
        roles["scout"] = autoroute.pick_one(router, "scout")
    if review and "review" in mode.steps and verify.critic != "never":
        roles["critic"] = autoroute.pick_one(router, "critic", exclude_vendors={worker.vendor})
    return [
        Call(f"{label} {c.label}", c.role, 0 if optional else c.low, c.high)
        for c in mode_calls(mode, roles, verify)
    ]


def build(
    title: str,
    calls: Sequence[Call],
    store: StateStore,
    pools: Mapping[tuple[ProviderName, str], PoolView],
    *,
    notes: Sequence[str] = (),
) -> Estimate:
    model = CostModel(store)
    kind = title if title in ("ask", "council") else "run"
    lines: list[Line] = []
    for call in calls:
        role = call.role
        free = is_free_call(role.provider, role.model)
        found = (
            None
            if free
            else model.estimate(role.provider, role.model, role.effort, min_samples=1, kind=kind)
        )
        samples = found.samples if found else 0
        lines.append(
            Line(
                call,
                pool_of(role),
                found.mean_fraction if found else None,
                0 if free else samples,
                free,
            )
        )
    return _total(title, lines, {key: view.used_5h for key, view in pools.items()}, notes)


def combine(tasks: Sequence[Estimate], *, parallel: int) -> Estimate:
    lines = [
        Line(
            Call(f"#{i} {line.call.label}", line.call.role, line.call.low, line.call.high),
            line.pool,
            line.per_call,
            line.samples,
            line.free,
        )
        for i, task in enumerate(tasks, 1)
        for line in task.lines
    ]
    used = {(p.provider, p.pool): p.used_now for task in tasks for p in task.pools}
    notes = list(dict.fromkeys(note for task in tasks for note in task.notes))
    if parallel > 1:
        notes.append("Busy providers can change the routing of parallel tasks.")
    return _total(f"batch ({len(tasks)} tasks)", lines, used, notes)


def _total(
    title: str,
    lines: list[Line],
    used: Mapping[tuple[ProviderName, str], float | None],
    notes: Sequence[str],
) -> Estimate:
    totals: dict[tuple[ProviderName, str], list[Line]] = {}
    for line in lines:
        totals.setdefault((line.call.role.provider, line.pool), []).append(line)
    pool_lines = []
    for (provider, pool), members in totals.items():
        priced = [m for m in members if m.per_call is not None]
        pool_lines.append(
            PoolLine(
                provider,
                pool,
                sum(m.call.low * (m.per_call or 0.0) for m in priced),
                sum(m.call.high * (m.per_call or 0.0) for m in priced),
                unknown=any(not m.free and m.per_call is None for m in members),
                free=all(m.free for m in members),
                used_now=used.get((provider, pool)),
            )
        )
    return Estimate(title, lines, pool_lines, tuple(notes))


def handoff_note(roles: Mapping[str, RoleSpec], verify: Verify) -> list[str]:
    """A stuck worker may hand over to another vendor; who is not known in advance."""
    if not verify.handoff or not verify.max_fixes or "worker" not in roles:
        return []
    return [
        f"if {roles['worker']} gets stuck, a worker of another vendor may take over: "
        f"up to {verify.max_fixes} more call(s), not counted above (--no-handoff to forbid)"
    ]


def render(found: Estimate) -> list[str]:
    out = [f"estimate: {found.title} (no agent is called)"]
    width = max((len(str(line.call.role)) for line in found.lines), default=0)
    out.extend(
        f"  {line.call.label:<11} {line.call.role!s:<{width}}  {line.calls:>4} call(s)  {line.cost}"
        for line in found.lines
    )
    if found.pools:
        out.append("5-hour windows:")
    for pool in found.pools:
        now = "?" if pool.used_now is None else f"{pool.used_now:.0%}"
        after = f"  → {pool.after}" if pool.after else ""
        out.append(f"  {pool.provider} / {pool.pool}: now {now}, {pool.change}{after}")
    out.extend(f"note: {note}" for note in found.notes)
    return out
