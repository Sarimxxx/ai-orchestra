"""Where a person takes part: the async ``Decider`` and the no-operator policy (A.4 step 3)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from orchestra.application import runs as app_runs
from orchestra.application.interaction import NoOperator, Restricted
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes.decisions import (
    CallbackDecider,
    Confirmation,
    PlanDecision,
    PlanReview,
    RepairPrompt,
)
from orchestra.modes.run import RunEngine, RunReport
from orchestra.providers import Antigravity, Codex
from tests.unit.test_run import make, repo, settings

__all__ = ["repo"]  # the fixture


class Recorder:
    """An async decider, as a window would be: records every request."""

    def __init__(self, *, confirm: bool = True, plans: list[PlanDecision] | None = None) -> None:
        self.answer = confirm
        self.plans = plans
        self.seen: list[object] = []

    @property
    def confirms(self) -> bool:
        return True

    @property
    def gates_plan(self) -> bool:
        return self.plans is not None

    @property
    def takes_notes(self) -> bool:
        return True

    async def confirm(self, request: Confirmation) -> bool:
        self.seen.append(request)
        return self.answer

    async def approve_plan(self, request: PlanReview) -> PlanDecision:
        self.seen.append(request)
        assert self.plans is not None
        return self.plans.pop(0)

    async def repair_note(self, request: RepairPrompt) -> str:
        self.seen.append(request)
        return ""


def _run(tmp_path: Path, repo: Path, decider: object, worker: str = "solve") -> RunReport:
    providers = {"codex": make(Codex, worker), "antigravity": make(Antigravity)}
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(settings(tmp_path), providers, store, decider=decider)  # type: ignore[arg-type]
        return asyncio.run(engine.run("auto", "make f return 2", repo))


def test_no_operator_refuses_edits_by_default(tmp_path: Path, repo: Path) -> None:
    report = _run(tmp_path, repo, NoOperator())
    assert report.status == "failed"
    assert report.steps[-1].detail == "stopped: edit not confirmed"
    assert report.commit is None


def test_no_operator_lets_allowed_actions_through(tmp_path: Path, repo: Path) -> None:
    report = _run(tmp_path, repo, NoOperator(frozenset({"edit", "verify", "commit"})))
    assert report.status == "done", report.steps
    assert report.commit


def test_no_operator_without_commit_leaves_the_worktree(tmp_path: Path, repo: Path) -> None:
    report = _run(tmp_path, repo, NoOperator(frozenset({"edit", "verify"})))
    assert report.commit is None
    assert "commit not confirmed; changes left in the worktree" in report.notes


def test_requests_name_the_run_action_and_target(tmp_path: Path, repo: Path) -> None:
    decider = Recorder(plans=[PlanDecision("revise", "smaller"), PlanDecision("approve")])
    report = _run(tmp_path, repo, decider, worker="buggy")
    assert report.status == "done", report.steps
    plans = [r for r in decider.seen if isinstance(r, PlanReview)]
    assert [p.revision for p in plans] == [0, 1]  # a late answer can be told apart
    confirms = [r for r in decider.seen if isinstance(r, Confirmation)]
    assert [c.action for c in confirms][:2] == ["edit", "verify"]
    assert confirms[-1].action == "commit" and confirms[-1].target == report.branch
    assert all(c.run_id == report.run_id and c.role.startswith("codex") for c in confirms)
    assert confirms[0].target == report.worktree
    notes = [r for r in decider.seen if isinstance(r, RepairPrompt)]
    assert [(n.round, n.limit) for n in notes] == [(1, 2)]


def test_a_cancel_ends_a_wait_for_a_decision(tmp_path: Path, repo: Path) -> None:
    class Never(Recorder):
        async def confirm(self, request: Confirmation) -> bool:
            await asyncio.Event().wait()  # nobody ever answers
            return True

    providers = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(settings(tmp_path), providers, store, decider=Never())  # type: ignore[arg-type]
        engine.cancel_poll_s = 0.05

        async def scenario() -> tuple[RunReport, float]:
            running = asyncio.create_task(engine.run("auto", "make f return 2", repo))
            for _ in range(400):
                await asyncio.sleep(0.05)
                runs = store.list_runs(mode_prefix="run:")
                if runs and store.steps(runs[0].id) and store.steps(runs[0].id)[0][2] == "done":
                    break
            await asyncio.sleep(0.2)  # now waiting at the edit confirmation
            asked = time.monotonic()
            store.request_cancel(store.list_runs(mode_prefix="run:")[0].id)
            return await running, time.monotonic() - asked

        report, took = asyncio.run(scenario())
    assert report.status == "cancelled"
    assert took < 5


def test_restricted_never_turns_confirmations_off() -> None:
    inner = CallbackDecider(lambda _q: False, lambda _p: PlanDecision("approve"), lambda _r, _l: "")
    limited = Restricted(inner, plan_gate=False, notes=False)
    assert limited.confirms and not limited.gates_plan and not limited.takes_notes
    request = Confirmation(1, "edit", "codex", "here", "ok?")
    assert asyncio.run(limited.confirm(request)) is False


def test_hooks_take_a_decider_or_callbacks_not_both(tmp_path: Path) -> None:
    hooks = app_runs.Hooks(decider=NoOperator(), confirm=lambda _q: True)
    with pytest.raises(OrchestraError, match="not both"):
        hooks.deciding()
    with StateStore(tmp_path / "x.sqlite3") as store, pytest.raises(ValueError, match="not both"):
        RunEngine(settings(tmp_path), {}, store, decider=NoOperator(), confirm=lambda _q: True)


def test_a_race_keeps_a_policy_but_drops_repair_notes(tmp_path: Path) -> None:
    hooks = app_runs.Hooks(decider=Recorder())
    decider = Restricted(hooks.deciding(), notes=False)
    assert decider.confirms and not decider.takes_notes
