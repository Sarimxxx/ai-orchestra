"""Reports of the application layer as plain dicts for the page (JSON, strings only).

Nothing here escapes text: the page shows every value with ``textContent``. Control
characters are removed, so a terminal-style escape an agent wrote cannot reach a log
copied from the window either.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from orchestra import batch, escalate, estimate, history, service
from orchestra.application import races
from orchestra.application.mergequeue import Queue
from orchestra.application.queries import ReviewOutcome
from orchestra.application.status import PoolStatus
from orchestra.autoroute import AutoRun
from orchestra.core.config import Settings
from orchestra.core.state import RunSummary
from orchestra.core.terminal import block
from orchestra.modes.council import CouncilResult
from orchestra.modes.run import RunReport
from orchestra.providers.registry import provider_type
from orchestra.roles import RoleSpec
from orchestra.routing.router import pool_of

Json = dict[str, Any]


def text(value: str | None) -> str:
    """Agent text, safe to show and to copy: no escape or control codes, lines kept."""
    return block(value or "")


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def pool(row: PoolStatus, now: datetime | None = None) -> Json:
    view, state = row.view, row.state
    snapshot = view.snapshot
    return {
        "provider": view.provider,
        "vendor": provider_type(view.provider).vendor,
        "pool": snapshot.pool if snapshot else None,
        "state": state.state if state else None,
        "reason": text(state.reason) if state else None,
        "fresh": view.fresh,
        "error": text(view.error) if view.error else None,
        "observed_at": _iso(snapshot.observed_at) if snapshot else None,
        "paid": [text(item) for item in view.paid],
        "windows": [
            {
                "kind": window.kind,
                "used": window.used_fraction,
                "resets_in": (
                    service.humanize(window.resets_at, now) if window.resets_at else None
                ),
            }
            for window in (snapshot.windows if snapshot else ())
        ],
    }


def race_agents(rows: Sequence[PoolStatus], settings: Settings) -> list[Json]:
    """Enabled non-human agents with readiness state, for the race picker."""
    providers = service.build_providers(settings)
    by_pool: dict[tuple[str, str], PoolStatus] = {}
    by_provider: dict[str, list[PoolStatus]] = {}
    for row in rows:
        name = row.view.provider
        by_provider.setdefault(name, []).append(row)
        if row.view.snapshot is not None:
            by_pool[(name, row.view.snapshot.pool)] = row

    agents: list[Json] = []
    for name, provider in providers.items():
        if provider.human:
            continue
        role = RoleSpec(name).with_defaults()
        target_pool = pool_of(role)
        match = by_pool.get((name, target_pool))
        if match is None:
            candidates = by_provider.get(name, [])
            match = candidates[0] if candidates else None
        state = match.state if match is not None else None
        ready = state is None or state.state != "blocked"
        reason = text(state.reason) if (state is not None and state.reason) else None
        if reason is None and match is not None and match.view.error:
            reason = text(match.view.error)
        agents.append(
            {
                "provider": name,
                "role": str(RoleSpec(name)),
                "vendor": provider_type(name).vendor,
                "ready": ready,
                "reason": reason,
            }
        )
    return agents


def run_row(
    summary: RunSummary, cost: history.RunCost, task: str | None, *, resumable: bool = False
) -> Json:
    return {
        "id": summary.id,
        "mode": summary.mode,
        "status": summary.status,
        "created": history.local_time(summary.created_at),
        "seconds": history.wall_seconds(summary),
        "calls": summary.calls,
        "providers": list(summary.providers),
        "branch": summary.branch,
        "proof": summary.proof,
        "cost": cost.describe(),
        "task": history.one_line(task or "", 200),
        "resumable": resumable,
        "is_race": summary.mode.startswith("race:"),
    }


def run_report(report: RunReport, *, resumable: bool = False) -> Json:
    review = report.review
    verification = report.verification
    return {
        "ok": report.status in ("done", "dry-run"),
        "type": "run",
        "run_id": report.run_id,
        "mode": report.mode,
        "status": report.status,
        "roles": dict(report.roles),
        "branch": report.branch,
        "worktree": report.worktree,
        "commit": report.commit,
        "resumable": resumable,
        "notes": [text(note) for note in report.notes],
        "steps": [
            {"kind": step.kind, "status": step.status, "detail": text(step.detail)}
            for step in report.steps
        ],
        "plan": text(report.plan.summary) if report.plan else None,
        "answer": text(report.research.answer) if report.research else None,
        "proof": report.proof,
        "checks": None if verification is None else verification.outcome,
        "findings": (
            []
            if review is None
            else [
                {
                    "severity": item.finding.severity,
                    "where": text(f"{item.finding.file}:{item.finding.line}"),
                    "title": text(item.finding.title),
                }
                for item in review.findings
            ]
        ),
    }


def answer(found: AutoRun) -> Json:
    result = found.result
    return {
        "ok": result.ok,
        "type": "ask",
        "provider": result.provider,
        "model": result.model,
        "tried": [str(choice.role) for choice in found.attempts],
        "text": text(result.text) if result.ok else "",
        "error": None if result.ok else text(f"{result.error}: {result.error_message}"),
        "warnings": [text(item) for item in result.warnings],
    }


def council(result: CouncilResult) -> Json:
    synthesis = result.synthesis
    return {
        "ok": bool(result.answered),
        "type": "council",
        "members": [
            {
                "label": member.label,
                "role": str(member.role),
                "answer": text(member.answer.answer) if member.answer else None,
                "confidence": member.answer.confidence if member.answer else None,
                "points": [text(p) for p in member.answer.key_points] if member.answer else [],
                "error": (None if member.answer else text(member.result.error_message or "failed")),
            }
            for member in result.members
        ],
        "synthesizer": str(result.synthesizer) if result.synthesizer else None,
        "synthesis": (
            None
            if synthesis is None
            else {
                "agreements": [text(item) for item in synthesis.agreements],
                "disagreements": [text(item) for item in synthesis.disagreements],
                "risks": [text(item) for item in synthesis.risks],
                "recommendation": text(synthesis.recommendation),
            }
        ),
        "synthesis_error": text(result.synthesis_error) if result.synthesis_error else None,
    }


def review(outcome: ReviewOutcome) -> Json:
    report = outcome.report
    return {
        "ok": any(item.review is not None for item in report.outcomes),
        "type": "review",
        "target": outcome.target,
        "critics": [
            {
                "role": str(item.critic),
                "verdict": item.review.verdict if item.review else None,
                "summary": text(item.review.summary) if item.review else None,
                "error": None if item.review else text(item.result.error_message or "failed"),
            }
            for item in report.outcomes
        ],
        "findings": [
            {
                "severity": item.finding.severity,
                "where": text(f"{item.finding.file}:{item.finding.line}"),
                "title": text(item.finding.title),
                "detail": text(item.finding.detail),
                "suggestion": text(item.finding.suggestion),
                "critics": list(item.critics),
            }
            for item in report.findings
        ],
        "unseen": [text(path) for path in report.unseen],
    }


def estimate_view(found: estimate.Estimate) -> Json:
    return {
        "title": text(found.title),
        "calls": [
            {
                "label": text(line.call.label),
                "role": str(line.call.role),
                "pool": line.pool,
                "calls": line.calls,
                "cost": line.cost,
                "free": line.free,
            }
            for line in found.lines
        ],
        "pools": [
            {
                "provider": line.provider,
                "pool": line.pool,
                "change": line.change,
                "used_now": line.used_now,
                "after": line.after,
                "free": line.free,
            }
            for line in found.pools
        ],
        "notes": [text(note) for note in found.notes],
        "not_counted": estimate.NOT_COUNTED,
    }


def race_view(found: races.RaceView) -> Json:
    return {
        "ok": found.status == "done",
        "type": "race",
        "status": found.status,
        "race_id": found.race_id,
        "mode": found.mode,
        "task": text(found.task),
        "winner": found.winner_run_id,
        "winner_branch": found.winner_branch,
        "decided_by": found.decided_by,
        "reason": text(found.reason) if found.reason else None,
        "judge": found.judge,
        "previous_winner": found.previous_winner,
        "previous_decided_by": found.previous_decided_by,
        "merged_run_id": found.merged_run_id,
        "excluded": [
            {"racer": text(item.racer), "reason": text(item.reason), "run_id": item.run_id}
            for item in found.excluded
        ],
        "notes": [text(note) for note in found.notes],
        "racers": [
            {
                "run_id": r.run_id,
                "racer": text(r.racer),
                "status": r.status,
                "proof": r.proof,
                "repairs": r.repairs,
                "diff": (
                    {"files": r.diff.files, "added": r.diff.added, "removed": r.diff.removed}
                    if r.diff is not None
                    else None
                ),
                "seconds": r.seconds,
                "time": history.format_seconds(r.seconds) if r.seconds is not None else None,
                "cost": r.cost.describe(),
                "notes": [text(note) for note in r.notes],
                "branch": r.branch,
                "commit": r.commit,
                "merged": r.merged,
                "winner": r.winner,
                "choosable": r.choosable,
                "resumable": r.resumable,
            }
            for r in found.racers
        ],
    }


def escalation_report(
    report: escalate.EscalationReport, resumable: Mapping[int, bool] | None = None
) -> Json:
    can = resumable or {}
    winner = report.winner
    return {
        "ok": report.status in ("done", "dry-run"),
        "type": "escalate",
        "escalation_id": report.escalation_id,
        "mode": report.mode,
        "status": report.status,
        "start": report.start,
        "winner": winner.report.run_id if winner and winner.report else None,
        "winner_tier": winner.tier if winner else None,
        "notes": [text(note) for note in report.notes],
        "rungs": [
            {
                "tier": rung.tier,
                "worker": str(rung.worker) if rung.worker else None,
                "status": rung.status,
                "run_id": rung.report.run_id if rung.report else None,
                "proof": rung.report.proof if rung.report else None,
                "branch": rung.report.branch if rung.report else None,
                "commit": rung.report.commit if rung.report else None,
                "skipped": text(rung.skipped),
                "error": text(rung.error),
                "notes": [text(n) for n in rung.report.notes] if rung.report else [],
                "resumable": (
                    can.get(rung.report.run_id, False)
                    if rung.report and rung.report.run_id is not None
                    else False
                ),
            }
            for rung in report.rungs
        ],
    }


def batch_report(report: batch.BatchReport, resumable: Mapping[int, bool] | None = None) -> Json:
    can = resumable or {}
    counts: dict[str, int] = {}
    for outcome in report.outcomes:
        counts[outcome.status] = counts.get(outcome.status, 0) + 1
    if report.ok:
        status_value = "done"
    elif report.outcomes and all(o.status == "cancelled" for o in report.outcomes):
        status_value = "cancelled"
    else:
        status_value = "failed"
    return {
        "ok": report.ok,
        "type": "batch",
        "status": status_value,
        "counts": counts,
        "outcomes": [
            {
                "index": outcome.index,
                "task": text(outcome.task.task),
                "mode": outcome.task.mode,
                "status": outcome.status,
                "run_id": outcome.report.run_id if outcome.report else None,
                "proof": outcome.report.proof if outcome.report else None,
                "branch": outcome.report.branch if outcome.report else None,
                "commit": outcome.report.commit if outcome.report else None,
                "error": text(outcome.error) if outcome.error else None,
                "resumable": (
                    can.get(outcome.report.run_id, False)
                    if outcome.report and outcome.report.run_id is not None
                    else False
                ),
            }
            for outcome in report.outcomes
        ],
    }


def merge_queue(queue: Queue) -> Json:
    """What would be merged and what was found, for the question and the result."""
    return {
        "into": queue.into,
        "repo": str(queue.repo),
        "steps": [
            {
                "run": step.run_id,
                "fate": step.fate,
                "outcome": step.outcome,
                "detail": text(step.detail),
            }
            for step in queue.steps
        ],
        "doubts": [text(doubt) for doubt in queue.doubts],
    }


def merge_report(queue: Queue, commit: str | None) -> Json:
    """``commit`` is where the branch is now; ``None``: it did not move."""
    declined = commit is None and bool(queue.merged)
    return {
        "ok": commit is not None,
        "type": "merge",
        "status": "cancelled" if declined else "done" if commit else "failed",
        "commit": commit,
        **merge_queue(queue),
    }
