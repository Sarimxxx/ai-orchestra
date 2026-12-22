"""Reports of the application layer as plain dicts for the page (JSON, strings only).

Nothing here escapes text: the page shows every value with ``textContent``. Control
characters are removed, so a terminal-style escape an agent wrote cannot reach a log
copied from the window either.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from orchestra import history, service
from orchestra.application.queries import ReviewOutcome
from orchestra.application.status import PoolStatus
from orchestra.autoroute import AutoRun
from orchestra.core.state import RunSummary
from orchestra.core.terminal import block
from orchestra.modes.council import CouncilResult
from orchestra.modes.run import RunReport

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


def run_row(summary: RunSummary, cost: history.RunCost, task: str | None) -> Json:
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
    }


def run_report(report: RunReport) -> Json:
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
