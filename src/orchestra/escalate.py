"""Escalation ladder: ``run --escalate`` (phase 13, step D.3).

The task starts on the cheapest tier (``quick``) and climbs (``standard`` → ``deep``) only
when that rung fails — the tests did not pass after the repair rounds, or the worker
gave up. Cheap tasks stay cheap; hard ones still get a strong model.

* One planner writes the plan once; every rung gets it (the plan is not re-bought).
* Each rung is an ordinary run in a fresh worktree from HEAD, with a worker routed for
  that tier (``[roles] worker`` fixed → that provider's model for the tier) and its own
  critic. A failed rung's branch is kept for inspection.
* The next rung's worker sees the failure log of the rung below (``PREVIOUS-ATTEMPT``):
  failed steps, notes and the tail of the test log.
* A rung whose finished work needs a person's yes (``orchestra.guard``) ends the ladder:
  ``--resume`` of that run asks again.
* A tier with no agent left (blocked pools, nothing new) is skipped with a note; the
  ladder never routes outside the plan (no paid overflow).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from orchestra import autoroute, estimate
from orchestra.checks import describe
from orchestra.core.config import ModeSpec, Tier
from orchestra.core.errors import OrchestraError
from orchestra.modes.pipelines import get_mode
from orchestra.modes.run import WORK_STEPS, RunEngine, RunReport
from orchestra.roles import RoleSpec
from orchestra.routing.router import Router
from orchestra.schemas import Plan
from orchestra.workspace import repo_root

TIERS: tuple[Tier, ...] = ("quick", "standard", "deep")
#: Characters of the failed rung's test log passed up the ladder (the tail is kept).
FAILURE_LOG_LIMIT = 6_000

Emit = Callable[[str], None]


@dataclass
class Rung:
    tier: Tier
    worker: RoleSpec | None = None
    report: RunReport | None = None
    skipped: str = ""  # why this tier ran nothing
    error: str = ""  # the run could not start or crashed

    @property
    def passed(self) -> bool:
        return self.report is not None and self.report.status == "done"

    @property
    def status(self) -> str:
        if self.report is not None:
            return self.report.status
        return "error" if self.error else "skipped"


@dataclass
class EscalationReport:
    escalation_id: int | None
    mode: str
    task: str
    start: Tier = "quick"
    rungs: list[Rung] = field(default_factory=list)
    plan: Plan | None = None
    notes: list[str] = field(default_factory=list)
    #: ``orchestra cancel`` stopped the ladder.
    cancelled: bool = False

    @property
    def winner(self) -> Rung | None:
        return next((rung for rung in self.rungs if rung.passed), None)

    @property
    def status(self) -> str:
        if self.escalation_id is None:
            return "dry-run"
        if self.winner is not None:
            return "done"
        return "cancelled" if self.cancelled else "failed"


def ladder(start: Tier = "quick") -> tuple[Tier, ...]:
    """The tiers from ``start`` up; starting at ``deep`` leaves nowhere to climb."""
    if start not in TIERS[:-1]:
        raise OrchestraError(f"--escalate starts at quick or standard, not {start!r}")
    return TIERS[TIERS.index(start) :]


def failure_log(rung: Rung) -> str:
    """What the next rung needs to know: which steps failed, why, and the test log tail."""
    lines = [f"Tier {rung.tier}, worker {rung.worker}: {rung.status}."]
    if rung.error:
        lines.append(f"error: {rung.error}")
    report = rung.report
    if report is not None:
        lines += [f"step {s.kind}: {s.detail}" for s in report.steps if s.status == "failed"]
        lines += [f"note: {note}" for note in report.notes]
        check = report.verification
        if check is not None and check.explained:
            lines += ["Failed tests:", describe(check.failures)]
        elif check is not None and not check.passed and check.log.strip():
            log = check.log.strip()
            if len(log) > FAILURE_LOG_LIMIT:
                log = "[… start cut]\n" + log[-FAILURE_LOG_LIMIT:]
            lines += ["Last test log:", log]
    return "\n".join(lines)


def headline(rung: Rung) -> str:
    """One line on a failed rung, for progress output and the ladder's meta."""
    report = rung.report
    if rung.error:
        return rung.error[:200]
    if report is not None:
        failed = [s for s in report.steps if s.status == "failed"]
        if failed:
            return f"{failed[-1].kind}: {failed[-1].detail[:200]}"
        if report.notes:
            return report.notes[-1][:200]
    return rung.status


def _pick(router: Router, tier: Tier, tried: list[RoleSpec]) -> tuple[RoleSpec | None, str]:
    decision = router.decide("worker", tier, exclude=tried, climb=True)
    if decision.chosen is None:
        return None, autoroute.explain_empty(decision)
    return decision.chosen.role, ""


def estimate_calls(
    router: Router, mode: ModeSpec, start: Tier, notes: list[str]
) -> list[estimate.Call]:
    tried: list[RoleSpec] = []
    calls = []
    for tier in ladder(start):
        worker, why = _pick(router, tier, tried)
        if worker is None:
            notes.append(f"{tier} skipped: {why}")
            continue
        calls.extend(estimate.branch_calls(router, mode, worker, tier, optional=bool(tried)))
        tried.append(worker)
    if not tried:
        raise OrchestraError("; ".join(notes))
    return calls


async def _shared_plan(
    engine: RunEngine, report: EscalationReport, mode: ModeSpec, cwd: Path, emit: Emit
) -> bool:
    """The planner writes one plan for every rung, read-only in the repository."""
    assert report.escalation_id is not None  # noqa: S101 - only real ladders plan
    router = await autoroute.make_router(
        engine.settings, engine.providers, engine.store, engine.strategy
    )
    planner = autoroute.pick_one(router, "planner")
    emit(f"escalate: plan by {planner} …")
    report.plan, detail = await engine.plan_only(
        report.escalation_id, mode, report.task, await repo_root(cwd), planner
    )
    if report.plan is None:
        report.cancelled = engine.store.cancel_requested(report.escalation_id)
        report.notes.append(f"no shared plan: {detail}")
        return False
    return True


def _record(engine: RunEngine, ladder_id: int, rung: Rung) -> None:
    store = engine.store
    run_id = rung.report.run_id if rung.report else None
    if run_id is not None:
        store.set_meta(run_id, "escalate", str(ladder_id))
        store.set_meta(run_id, "escalate.tier", rung.tier)
    store.set_meta(
        ladder_id, f"rung.{rung.tier}", f"{rung.status} · run {run_id} · worker {rung.worker}"
    )
    if rung.passed:
        store.set_meta(ladder_id, "winner", str(run_id))
        store.set_meta(ladder_id, "winner.tier", rung.tier)


def _stops(engine: RunEngine, report: EscalationReport, rung: Rung, emit: Emit) -> bool:
    """Whether this rung ends the ladder."""
    if rung.passed:
        emit(f"escalate: {rung.tier} passed")
        return True
    if engine.store.cancel_requested(report.escalation_id or 0):
        report.cancelled = True
        report.notes.append("cancelled by 'orchestra cancel'; no higher tier was tried")
        emit("escalate: cancelled")
        return True
    if rung.report is not None and rung.report.held:
        # the work is finished and waits for a person: a stronger agent is no answer
        report.notes += rung.report.notes
        emit(f"escalate: {rung.tier} stopped — {headline(rung)}")
        return True
    return False


async def run_escalation(
    engine: RunEngine,
    mode_name: str,
    task: str,
    cwd: Path,
    *,
    start: Tier = "quick",
    dry_run: bool = False,
    emit: Emit = lambda _line: None,
) -> EscalationReport:
    tiers = ladder(start)
    mode = get_mode(engine.settings, mode_name)
    if not mode.writes or not set(mode.steps) & WORK_STEPS:
        raise OrchestraError(f"mode {mode_name!r} writes nothing; there is nothing to escalate")
    report = EscalationReport(None, mode_name, task, start)
    tried: list[RoleSpec] = []

    async def next_worker(rung: Rung) -> bool:
        # A fresh router per rung: the rung below may have moved the pools.
        router = await autoroute.make_router(
            engine.settings, engine.providers, engine.store, engine.strategy
        )
        rung.worker, rung.skipped = _pick(router, rung.tier, tried)
        if rung.worker is None:
            report.notes.append(f"{rung.tier} skipped: {rung.skipped}")
            return False
        tried.append(rung.worker)
        return True

    if dry_run:
        for tier in tiers:
            rung = Rung(tier)
            report.rungs.append(rung)
            if await next_worker(rung):
                rung.report = await engine.run(
                    mode_name, task, cwd, dry_run=True, worker=rung.worker
                )
        return report

    store = engine.store
    report.escalation_id = ladder_id = engine.open_run(f"escalate:{mode_name}")
    try:
        for key, value in (
            ("mode", mode_name),
            ("task", task),
            ("cwd", str(cwd)),
            ("start", start),
        ):
            store.set_meta(ladder_id, key, value)

        if "plan" in mode.steps and not await _shared_plan(engine, report, mode, cwd, emit):
            engine.finish(ladder_id, report.status)
            return report

        hint = ""
        for tier in tiers:
            if store.cancel_requested(ladder_id):  # audit R10: no new rung after a cancel
                report.cancelled = True
                report.notes.append("cancelled by 'orchestra cancel'; no higher tier was tried")
                break
            rung = Rung(tier)
            report.rungs.append(rung)
            if not await next_worker(rung):
                store.set_meta(ladder_id, f"rung.{tier}", f"skipped: {rung.skipped}"[:2000])
                continue
            emit(f"escalate: {tier} → {rung.worker} …")
            try:
                # The ladder changes the agent itself: no handoff inside a rung.
                rung.report = await engine.run(
                    mode_name,
                    task,
                    cwd,
                    worker=rung.worker,
                    plan=report.plan,
                    hint=hint,
                    handoff=False,
                    parent=ladder_id,
                )
            except OrchestraError as exc:
                rung.error = str(exc)
            _record(engine, ladder_id, rung)
            if _stops(engine, report, rung, emit):
                break
            emit(f"escalate: {tier} failed — {headline(rung)}")
            hint = failure_log(rung)
        engine.finish(ladder_id, report.status)
    except Exception:
        engine._close_if_open(ladder_id)
        raise
    return report
