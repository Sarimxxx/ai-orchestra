"""Race mode: ``run --race codex,claude-code,copilot`` (phase 13, step D.2).

Two to four agents from *different* vendors solve the same task at the same time, each
in its own worktree and branch, with the usual repair rounds driven by the tests.

* One planner writes the plan once and every racer gets it (the plan is not raced).
* Tests pick the winner: exactly one racer passed → it wins. A lone finisher whose code
  no test ran wins by ``walkover``, not by tests (ADR 0015).
* A tie (several passed, or the mode has no tests) goes to a **blind judge**: it sees
  the diffs as candidates A, B, C in random order, never who wrote them, and comes from
  a vendor outside the tie when one is available. If it gives no valid answer, fewer
  repair rounds and then the smaller diff win.
* Losing branches are kept; nothing is merged — the user merges the winner.

A racer whose pool is blocked drops out before the start; with fewer than two left the
race is parked (no paid overflow).
"""

from __future__ import annotations

import asyncio
import json
import random
import string
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from orchestra import autoroute, estimate, service
from orchestra.batch import unexpected_error
from orchestra.core.config import ModeSpec
from orchestra.core.errors import NoAgentError, OrchestraError
from orchestra.diffs import condense
from orchestra.guard import diff_secrets, visible
from orchestra.modes.common import checked, run_role
from orchestra.modes.pipelines import get_mode
from orchestra.modes.run import WORK_STEPS, RunEngine, RunReport
from orchestra.prompts import compose, data_block
from orchestra.providers import TaskRequest
from orchestra.roles import RoleSpec
from orchestra.routing.router import Router, pool_of
from orchestra.schemas import Plan, RaceVerdict, strict_json_schema
from orchestra.workspace import branch_diff, git, repo_root

MIN_RACERS, MAX_RACERS = 2, 4
#: Characters of each candidate's diff shown to the judge.
JUDGE_DIFF_LIMIT = 60_000

JUDGE_RULES = (
    "You are a blind judge. Several candidates solved the same task independently; you do "
    "not know who wrote which. Pick the one you would merge: it must solve the task fully "
    "and correctly; then prefer the smaller, clearer change with better tests. Modify "
    "nothing. Answer with the candidate's label."
)

Emit = Callable[[str], None]

#: The racer RoleSpec string running in the current asyncio task, if inside ``_race_one``.
_current_racer: ContextVar[str | None] = ContextVar("orchestra_racer", default=None)


def current_racer() -> str | None:
    """The racer label active in the current asyncio task, or ``None``."""
    return _current_racer.get()


@dataclass
class RaceEntry:
    racer: RoleSpec
    report: RunReport | None = None
    error: str | None = None
    tested: bool = False  # verification ran real tests and they passed
    repairs: int = 0
    diff_lines: int = 0
    diff: str = field(default="", repr=False)

    @property
    def finished(self) -> bool:
        return self.report is not None and self.report.status in ("done", "dry-run")


@dataclass
class RaceReport:
    race_id: int | None
    mode: str
    task: str
    entries: list[RaceEntry] = field(default_factory=list)
    winner: int | None = None  # index into entries
    decided_by: str | None = None  # tests | walkover | judge | fallback | person
    reason: str = ""
    judge: str | None = None
    plan: Plan | None = None
    notes: list[str] = field(default_factory=list)
    #: ``orchestra cancel`` stopped the race.
    cancelled: bool = False

    @property
    def status(self) -> str:
        if self.race_id is None:
            return "dry-run"
        if self.cancelled:
            return "cancelled"
        return "done" if self.winner is not None else "failed"


def check_racers(racers: Sequence[RoleSpec]) -> None:
    if not MIN_RACERS <= len(racers) <= MAX_RACERS:
        raise OrchestraError(f"--race needs {MIN_RACERS} to {MAX_RACERS} agents, comma-separated")
    vendors = [racer.vendor for racer in racers]
    if len(set(vendors)) != len(vendors):
        raise OrchestraError(
            "--race needs agents from different vendors (one account per vendor): "
            + ", ".join(str(racer) for racer in racers)
        )


def _ready(
    router: Router,
    racers: Sequence[RoleSpec],
    notes: list[str],
    excluded: list[dict[str, Any]] | None = None,
) -> list[RoleSpec]:
    """Racers whose provider is enabled and whose pool is not blocked."""
    ready: list[RoleSpec] = []
    blocked = False
    for racer in racers:
        role = racer.with_defaults()
        view = router.pools.get((role.provider, pool_of(role)))
        if role.provider not in router.available:
            why = "provider not enabled"
            notes.append(f"{racer} left out: {why}")
            if excluded is not None:
                excluded.append({"racer": str(racer), "reason": why, "run_id": None})
        elif view is not None and view.state == "blocked":
            blocked = True
            why = f"pool blocked ({view.reason})"
            notes.append(f"{racer} left out: {why}")
            if excluded is not None:
                excluded.append({"racer": str(racer), "reason": why, "run_id": None})
        else:
            ready.append(racer)
    if len(ready) < MIN_RACERS:
        raise NoAgentError("fewer than two racers can start: " + "; ".join(notes), parked=blocked)
    return ready


def estimate_calls(
    router: Router, mode: ModeSpec, racers: Sequence[RoleSpec], notes: list[str]
) -> list[estimate.Call]:
    ready = _ready(router, racers, notes)
    calls = []
    for index, racer in enumerate(ready, 1):
        calls.extend(
            estimate.branch_calls(
                router, mode, racer.with_defaults(), f"racer {index}", review=False
            )
        )
    decision = router.decide("critic", exclude_vendors={r.vendor for r in ready})
    judge = decision.chosen or router.decide("critic").chosen
    if judge:
        calls.append(estimate.Call("judge", judge.role, 0, 1))
    return calls


def _diff_lines(diff: str) -> int:
    return sum(
        1 for line in diff.splitlines() if line[:1] in "+-" and not line.startswith(("+++", "---"))
    )


def _diff_stat(diff: str) -> dict[str, int]:
    files = 0
    added = 0
    removed = 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            files += 1
        elif line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    if files == 0 and (added or removed):
        files = 1
    return {"files": files, "added": added, "removed": removed}


def _save_race_meta(
    engine: RunEngine,
    race_id: int,
    report: RaceReport,
    excluded: list[dict[str, Any]],
) -> None:
    store = engine.store
    if report.reason:
        store.set_meta(race_id, "reason", report.reason)
    if report.judge:
        store.set_meta(race_id, "judge", report.judge)
    if excluded:
        store.set_meta(race_id, "excluded", json.dumps(excluded, ensure_ascii=False))
    if report.notes:
        store.set_meta(race_id, "notes", json.dumps(report.notes, ensure_ascii=False))


def _fallback_key(entry: RaceEntry) -> tuple[int, int]:
    return entry.repairs, entry.diff_lines


async def _race_one(
    engine: RunEngine, report: RaceReport, cwd: Path, racer: RoleSpec, emit: Emit
) -> RaceEntry:
    entry = RaceEntry(racer)
    if report.race_id is not None:
        emit(f"race: {racer} starts")
    token = _current_racer.set(str(racer))
    try:
        # A racer stays its own vendor: no handoff, or racers would collide.
        result = await engine.run(
            report.mode,
            report.task,
            cwd,
            dry_run=report.race_id is None,
            worker=racer,
            plan=report.plan,
            review=False,
            handoff=False,
            parent=report.race_id,
        )
        if report.race_id is not None and result.run_id is not None:
            engine.store.set_meta(result.run_id, "race", str(report.race_id))
            if result.notes:
                engine.store.set_meta(
                    result.run_id, "race.notes", json.dumps(result.notes, ensure_ascii=False)
                )
            if result.risks:
                engine.store.set_meta(
                    result.run_id, "race.risks", json.dumps(result.risks, ensure_ascii=False)
                )
        entry.report = result
    except OrchestraError as exc:
        entry.error = str(exc)
    except Exception as exc:
        entry.error = unexpected_error(exc)
    finally:
        _current_racer.reset(token)
    if report.race_id is not None:
        emit(f"race: {racer} {entry.report.status if entry.report else 'error'}")
    return entry


async def _measure_all(
    store: Any,
    report: RaceReport,
    repo: Path,
    excluded: list[dict[str, Any]],
) -> None:
    for entry in report.entries:
        if entry.report is None and entry.error:
            excluded.append({"racer": str(entry.racer), "reason": entry.error, "run_id": None})
        meta = store.meta(entry.report.run_id or 0) if entry.report else {}
        note = await _measure(entry, repo, meta)
        if note:
            report.notes.append(note)
            excluded.append(
                {
                    "racer": str(entry.racer),
                    "reason": note,
                    "run_id": entry.report.run_id if entry.report else None,
                }
            )
        elif entry.report is not None and entry.report.run_id is not None and entry.diff:
            store.set_meta(entry.report.run_id, "diff.stat", json.dumps(_diff_stat(entry.diff)))


async def run_race(
    engine: RunEngine,
    mode_name: str,
    task: str,
    cwd: Path,
    racers: Sequence[RoleSpec],
    *,
    dry_run: bool = False,
    emit: Emit = lambda _line: None,
    shuffle: random.Random | None = None,
) -> RaceReport:
    check_racers(racers)
    mode = get_mode(engine.settings, mode_name)
    if not mode.writes or not set(mode.steps) & WORK_STEPS:
        raise OrchestraError(f"mode {mode_name!r} writes nothing; there is nothing to race")
    report = RaceReport(None, mode_name, task)
    router = await autoroute.make_router(
        engine.settings, engine.providers, engine.store, engine.strategy
    )
    excluded: list[dict[str, Any]] = []
    ready = _ready(router, racers, report.notes, excluded)
    repo = await repo_root(cwd)
    store = engine.store

    async def compete() -> list[RaceEntry]:
        return list(await asyncio.gather(*(_race_one(engine, report, cwd, r, emit) for r in ready)))

    if dry_run:
        report.entries = await compete()
        return report

    report.race_id = race_id = engine.open_run(f"race:{mode_name}")
    try:
        for key, value in (
            ("mode", mode_name),
            ("task", task),
            ("cwd", str(cwd)),
            ("racers", ",".join(map(str, ready))),
        ):
            store.set_meta(race_id, key, value)

        if "plan" in mode.steps:
            planner = autoroute.pick_one(router, "planner")
            emit(f"race: plan by {planner} …")
            report.plan, detail = await engine.plan_only(race_id, mode, task, repo, planner)
            if report.plan is None:
                report.cancelled = store.cancel_requested(race_id)
                report.notes.append(f"no shared plan: {detail}")
                _save_race_meta(engine, race_id, report, excluded)
                engine.finish(race_id, report.status)
                return report

        report.entries = await compete()
        if store.cancel_requested(race_id):
            report.cancelled = True
            report.notes.append("cancelled by 'orchestra cancel'; no winner was picked")
            _save_race_meta(engine, race_id, report, excluded)
            engine.finish(race_id, report.status)
            return report
        await _measure_all(store, report, repo, excluded)

        await _decide(engine, report, repo, emit, shuffle or random.SystemRandom())
        if store.cancel_requested(race_id):  # audit R10: a cancel while the judge worked
            report.cancelled, report.winner = True, None
            report.notes.append("cancelled by 'orchestra cancel' while the winner was picked")
        if report.winner is not None:
            won = report.entries[report.winner]
            assert won.report is not None  # noqa: S101 - only finished entries can win
            for key, value in (
                ("winner", str(won.report.run_id)),
                ("winner.branch", won.report.branch or ""),
                ("decided_by", report.decided_by or ""),
            ):
                store.set_meta(race_id, key, value)
        _save_race_meta(engine, race_id, report, excluded)
        engine.finish(race_id, report.status)
    except Exception:
        engine._close_if_open(race_id)
        raise
    return report


async def _measure(entry: RaceEntry, repo: Path, meta: dict[str, str]) -> str | None:
    report = entry.report
    if report is None:
        return None
    entry.repairs = sum(1 for step in report.steps if step.kind.startswith("repair-"))
    if report.status != "done" or not report.branch:
        return None
    commit = meta.get("proof.commit")
    head = await git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{report.branch}")
    if not commit or not head.ok or head.stdout_text.strip() != commit:
        # Even an untested diff can win by walkover.
        return f"{report.branch} excluded: missing branch or no matching checked commit"
    entry.tested = report.proof in ("tests", "tests+review")
    if meta.get("base"):
        entry.diff = await branch_diff(repo, meta["base"], commit)
        entry.diff_lines = _diff_lines(entry.diff)
    return None


async def _decide(
    engine: RunEngine, report: RaceReport, repo: Path, emit: Emit, shuffle: random.Random
) -> None:
    finished = [i for i, entry in enumerate(report.entries) if entry.finished and entry.diff]
    tested = [i for i in finished if report.entries[i].tested]
    pool = tested or finished
    if not pool:
        report.reason = "no racer finished with a change"
        return
    if len(pool) == 1:
        report.winner, report.decided_by = pool[0], "tests" if tested else "walkover"
        report.reason = (
            "the only racer that passed the tests"
            if tested
            else "the only racer that finished; no original test backs it"
        )
        return
    if not tested:
        report.notes.append(
            "tests could not decide (none ran, or only changed ones pass); asking the judge"
        )
    picked = await _judge(engine, report, repo, pool, emit=emit, shuffle=shuffle)
    if picked is not None:
        report.winner, report.decided_by = picked
        return
    report.winner = min(pool, key=lambda i: _fallback_key(report.entries[i]))
    report.decided_by = "fallback"
    report.reason = "judge gave no answer: fewest repair rounds, then the smallest diff"


async def _judge(
    engine: RunEngine,
    report: RaceReport,
    repo: Path,
    pool: list[int],
    *,
    emit: Emit,
    shuffle: random.Random,
) -> tuple[int, str] | None:
    router = await autoroute.make_router(
        engine.settings, engine.providers, engine.store, engine.strategy
    )
    for i in pool:  # nobody agreed to show it to another vendor
        if await asyncio.to_thread(diff_secrets, report.entries[i].diff):
            racer = report.entries[i].racer
            report.notes.append(f"no judge was asked: the change of {racer} may contain a secret")
            return None
    authors = {report.entries[i].racer.vendor for i in pool}
    decision = router.decide("critic", exclude_vendors=authors)
    if decision.chosen is None:
        decision = router.decide("critic")
        if decision.chosen is not None:
            report.notes.append("no judge outside the finalists' vendors; blind judging only")
    if decision.chosen is None:
        report.notes.append("no judge available: " + autoroute.explain_empty(decision))
        return None
    judge = decision.chosen.role
    report.judge = str(judge)
    order = list(pool)
    shuffle.shuffle(order)
    labels = dict(zip(string.ascii_uppercase, order, strict=False))
    parts = [JUDGE_RULES, f"Task:\n{report.task}"]
    if report.plan is not None:
        parts.append(data_block("PLAN", report.plan.model_dump_json(indent=2)))
    unseen: set[str] = set()
    for label, index in labels.items():
        entry = report.entries[index]
        changed = entry.report is not None and entry.report.proof == "tests-changed"
        tests = "pass only as this candidate changed them" if changed else "no tests ran"
        tests = "passed" if entry.tested else tests
        diff, hidden = condense(entry.diff)
        unseen.update(hidden)
        if len(diff) > JUDGE_DIFF_LIMIT:
            diff = diff[:JUDGE_DIFF_LIMIT] + "\n[diff cut]"
        parts.append(f"Candidate {label}: tests {tests}, {entry.repairs} repair round(s).")
        parts.append(data_block(f"CANDIDATE-{label}", diff))
    if unseen:
        names = ", ".join(map(visible, sorted(unseen)[:5]))
        report.notes.append(f"the judge saw only the numbers of long lock files: {names}")
    emit(f"race: blind judge {judge} compares {', '.join(labels)} …")
    request = TaskRequest(
        prompt=compose(*parts),
        cwd=repo,
        model=judge.model,
        effort=judge.effort,
        access="read-only",
        json_schema=strict_json_schema(RaceVerdict),
    )
    assert report.race_id is not None  # noqa: S101 - judging happens only in real races
    record = service.make_recorder(engine.store, report.race_id)
    result = await run_role(engine.providers, "judge", judge, request, record)
    verdict, result = checked(RaceVerdict, result)
    label = verdict.winner.strip().upper() if verdict else ""
    if verdict is None or label not in labels:
        problem = result.error_message if verdict is None else f"unknown label {verdict.winner!r}"
        report.notes.append(f"judge {judge} failed: {problem}")
        return None
    report.reason = verdict.reason.strip()[:500]
    return labels[label], "judge"
