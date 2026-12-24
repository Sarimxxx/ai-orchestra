"""The verify-first run engine (STORM pattern: one central controller).

* Writing modes work in an isolated git worktree on a fresh branch; the user's files are
  never touched and only the controller commits.
* A single worker edits; a critic from a *different vendor* reviews the diff with the
  test log; up to ``max_fixes`` repair rounds; tests — not agents — decide success.
* A worker still stuck after its rounds hands the task, once, to a worker of another
  vendor that sees the failure (``verify.handoff``); that worker gets its own rounds.
* An agent that fails (a limit, a crash, a hang) does not end the run: a passing error gets
  one more try, then another agent takes over (:meth:`RunEngine._agent`).
* ``RunReport.proof`` says what backs a finished run: tests, a review, both or nothing
  (ADR 0015).
* Before the commit ``orchestra.guard`` checks the exact content: secrets, CI, git hooks,
  agent settings and invisible characters need a person's yes, else the run stops. So does
  a file outside a mode that only writes tests or documentation (``orchestra.scope``).
* The test that reproduces a bug is locked once written: every check runs it as it was.
* The checks also run on the code from before the run, while the planner works: tests that
  failed there already are not the worker's fault, and nobody pays to repair them.
* If a change edits older tests or the settings of the test runner, the original ones run
  against the new code too, in a clean worktree (``orchestra.originals``).
* Every step is checkpointed in SQLite, so ``--resume`` continues after a crash or a
  quota pause.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Callable, Collection, Coroutine, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from orchestra import autoroute, evidence, guard, originals, project, scope, service
from orchestra.checks import Check, Failure, describe
from orchestra.core import progress
from orchestra.core.config import ModeSpec, Project, Settings, Strategy
from orchestra.core.errors import DiffTooLargeError, NoAgentError, OrchestraError
from orchestra.core.models import Proof, ProviderName
from orchestra.core.state import PARENT_KEY, StateStore
from orchestra.events import (
    Activity,
    Line,
    ObservedDecider,
    Payload,
    Publish,
    RunFinished,
    RunStarted,
    StepChanged,
    no_events,
)
from orchestra.modes.common import call, checked, provider_for
from orchestra.modes.decisions import (
    Action,
    CallbackDecider,
    Confirmation,
    Decider,
    PlanReview,
    RepairPrompt,
)
from orchestra.modes.decisions import ApprovePlan as ApprovePlan  # noqa: PLC0414 - re-export
from orchestra.modes.decisions import Confirm as Confirm  # noqa: PLC0414 - re-export
from orchestra.modes.decisions import PlanDecision as PlanDecision  # noqa: PLC0414 - re-export
from orchestra.modes.decisions import RepairNote as RepairNote  # noqa: PLC0414 - re-export
from orchestra.modes.decisions import ask_person as ask_person  # noqa: PLC0414 - re-export
from orchestra.modes.pipelines import get_mode
from orchestra.modes.review import ReviewReport, run_review
from orchestra.prompts import compose, data_block
from orchestra.providers import Provider, TaskRequest, TaskResult
from orchestra.providers.base import Access, ErrorKind
from orchestra.roles import RoleSpec, parse_role
from orchestra.routing.load import ProviderLoad
from orchestra.routing.router import RouteDecision, Router, pool_of
from orchestra.schemas import Plan, Research, strict_json_schema
from orchestra.workspace import (
    VerifyResult,
    Workspace,
    base_copy,
    commit,
    create_workspace,
    has_uncommitted_changes,
    head_commit,
    hook_dirs,
    is_pytest,
    mixed_tree,
    put_back,
    python_path,
    refuse_moved,
    repo_root,
    return_to,
    set_up,
    show_command,
    slugify,
    tree_changes,
    tree_entries,
    undo,
    unrecorded,
    verify,
    workspace_diff,
    workspace_tree,
)

_T = TypeVar("_T")

#: Re-plans one run may ask for before the gate gives up.
MAX_PLAN_REVISIONS = 5


#: Steps in which the worker edits files.
WORK_STEPS = frozenset({"implement", "repro", "tests", "docs"})
#: Steps after which a test must exist: "no tests ran" is then a failure of the worker.
TEST_STEPS = frozenset({"tests", "expect-fail"})
TESTS_MISSING = (
    "A check ran no test, although this project or this task has tests for it: they were "
    "removed, renamed, skipped or cannot be collected, or the code ends the test runner before "
    "it is done. Repair that, so that the verification command runs them."
)
ORIGINALS_FAIL = (
    "The checks pass only because this change edits tests, or settings of the test runner, that "
    "existed before. The original tests fail with the new code; their log follows. This task "
    "must not change behaviour: undo those edits and make the original tests pass."
)
JUDGE_EDITS = (
    "This change edits tests, or settings of the test runner, that existed before "
    "(EDITED-TESTS). The original ones do not pass with the new code (ORIGINAL-TEST-LOG). "
    "Decide for every such edit whether the task itself requires it. If it does not, the code "
    "may be wrong and the test bent to agree with it: report that as a finding of severity high."
)
FAILED_BEFORE = (
    "These tests failed before you started. Make them pass if the task asks for it. Otherwise "
    "leave them alone: do not change, skip or delete them."
)
RED_BEFORE = (
    "The checks failed before you started, too; the end of their log from then follows. What "
    "failed there is only your business if the task asks for it."
)
JUDGE_OLD_FAILURES = (
    "The checks are red, but only with tests that failed before this change as well "
    "(OLD-FAILURES). If the task requires one of them to pass, report that as a finding of "
    "severity high."
)
CHECKS = (
    "These commands decide whether the work is accepted. Run them yourself, exactly as they are "
    "and in the current directory, before you finish:"
)
Emit = Callable[[str], None]
#: Errors that may be gone on the next try. A limit or a missing login stays, and a second
#: hang would cost the whole time limit again.
PASSING_ERRORS: frozenset[ErrorKind] = frozenset({"failed", "invalid-output"})
#: The agent's quota pool is of no use for the rest of the run.
SPENT_ERRORS: frozenset[ErrorKind] = frozenset({"quota", "auth"})

INTERRUPTED = (
    "Your last attempt at this step was stopped in the middle ({}). Its changes, if any, are in "
    "the working tree: keep what is right, undo what is wrong, and finish the step."
)
WORKER_RULES = (
    "Rules: make the minimal change that fully solves the task; work only inside the current "
    "directory; do not run git commands; do not touch unrelated files; keep existing tests "
    "passing."
)
NUDGE = (
    "You did not change any file. Make the edits now with your file-editing tools; do not "
    "only describe them, and do not ask questions — decide and act."
)
STEP_PROMPTS: Mapping[str, str] = {
    "implement": "Implement the task in this repository.",
    "repro": (
        "Add ONE automated test that reproduces the problem described in the task and FAILS "
        "with the current code. Do not fix the problem yet and do not change production code."
    ),
    "tests": "Add or extend automated tests for the task. Do not change production code.",
    "docs": "Write or update documentation for the task. Do not change code behaviour.",
}
SCOPE_RULE = (
    "This mode changes only {}. A change to any other file stops the run until a person accepts it."
)
_SCOPE_NAMES: Mapping[scope.Scope, str] = {
    "tests": "test files (in a test folder, or named the way the test runner expects)",
    "docs": "documentation files",
}
LOCKED = (
    "These files reproduce the problem and are locked. Any edit to them is undone before the "
    "checks run: make them pass by changing the code."
)


@dataclass(frozen=True, slots=True)
class _Lock:
    """The reproduction as it was when it was written."""

    tree: str
    #: Test files: put back before every check.
    files: tuple[str, ...]
    #: Files with production code in them (Rust keeps unit tests there): the fix has to
    #: change them, so they stay open and a person decides (``unlocked-test``).
    loose: tuple[str, ...] = ()


@dataclass
class StepLog:
    kind: str
    status: str  # done | failed | skipped
    detail: str = ""


@dataclass
class RunReport:
    run_id: int | None
    mode: str
    task: str
    status: str  # done | failed | cancelled | dry-run
    roles: dict[str, str] = field(default_factory=dict)
    steps: list[StepLog] = field(default_factory=list)
    branch: str | None = None
    worktree: str | None = None
    commit: str | None = None
    plan: Plan | None = None
    research: Research | None = None
    review: ReviewReport | None = None
    verification: VerifyResult | None = None
    notes: list[str] = field(default_factory=list)
    #: What backs the result; ``None`` unless the run is done and wrote something.
    proof: Proof | None = None
    #: Findings of ``orchestra.guard`` that need a person's yes, one line each.
    risks: list[str] = field(default_factory=list)
    #: Nobody said yes to ``risks``: the work is finished but not committed.
    held: bool = False


@dataclass
class _Context:
    run_id: int
    mode: ModeSpec
    task: str
    cwd: Path
    roles: dict[str, RoleSpec]
    workspace: Workspace | None = None
    plan: Plan | None = None
    verification: VerifyResult | None = None
    review: ReviewReport | None = None
    fixes: int = 0
    #: Failure log of a cheaper attempt (the escalation ladder), shown to the worker.
    hint: str = ""
    #: Whether a stuck worker may hand the task to another vendor (once per run).
    handoff: bool = True
    #: Repair rounds done when the handoff happened; ``None`` = no handoff yet.
    handoff_at: int | None = None
    #: What the stuck worker did, shown to the worker that took over.
    handoff_note: str = ""
    #: Worker calls so far, and after how many of them the code was last checked and
    #: reviewed: tells which steps a resumed run still has to do.
    edits: int = 0
    verified_at: int | None = None
    reviewed_at: int | None = None
    #: The content (git tree) that was checked and reviewed: evidence about any other
    #: content, whoever changed it, proves nothing about the commit.
    verified_tree: str | None = None
    reviewed_tree: str | None = None
    #: What was committed: a person may have edited the worktree after the review.
    committed_tree: str | None = None
    #: The verification commands found before the first edit: they always run, so an edit
    #: can add a check but not remove one.
    checks: list[Check] = field(default_factory=list)
    #: The ones that came with an edit.
    later_checks: list[Check] = field(default_factory=list)
    #: The user's settings for this repository.
    project: Project = field(default_factory=Project)
    #: The content (git tree) that the project's setup last ran on.
    setup_tree: str | None = None
    #: The last setup failed: whatever it installs may be half there.
    setup_broken: bool = False
    #: The checks on the code from before the run, started at most once.
    base_check: asyncio.Task[VerifyResult] | None = None
    #: The last critic that answered blocked the change (kept for ``--resume``).
    blocked: bool = False
    #: The checks found no test although there should be one (:data:`TESTS_MISSING`).
    tests_missing: bool = False
    #: Edited tests or runner settings without which the checks do not pass, and what the
    #: original ones said.
    changed_tests: tuple[str, ...] = ()
    original: VerifyResult | None = None
    #: Files git does not record without which the checks do not pass.
    leans_on: tuple[str, ...] = ()
    #: Whether a check ran tests before the change. That never changes, so it is asked once.
    ran_before: dict[str, bool] = field(default_factory=dict)
    #: The checks fail, but not because of the change: only with tests that failed before,
    #: or it is documentation, which cannot repair any.
    failed_before: bool = False
    #: Tests that fail now exactly as they did before the run, unless the task names them.
    inherited: tuple[Failure, ...] = ()
    #: The reproduction test, once it is written.
    lock: _Lock | None = None
    #: A failed critic was already replaced (once per run).
    critic_replaced: bool = False
    #: The content with a possible secret and the critic a person agreed to show it to.
    shown: set[tuple[str, str]] = field(default_factory=set)
    #: Quota pools (provider, pool) that failed with :data:`SPENT_ERRORS`.
    down: set[tuple[str, str]] = field(default_factory=set)
    #: The pools whose agent failed in a role: it does not get that role back.
    gave_up: dict[str, set[tuple[str, str]]] = field(default_factory=dict)
    #: Where notes go; a plan made for a race or a ladder has no report of its own.
    report: RunReport | None = None
    #: Agents that joined the run count as busy until it ends.
    held: contextlib.ExitStack[bool | None] = field(default_factory=contextlib.ExitStack)

    def note(self, text: str) -> None:
        if self.report is not None:
            self.report.notes.append(text)

    @property
    def checks_failed(self) -> bool:
        """The checks give the worker something to fix; "no tests at all" does not."""
        check = self.verification
        if check is None or self.failed_before:
            return False
        if self.tests_missing or self.must_keep_tests:
            return True
        return not (check.passed or check.nothing_ran)

    @property
    def must_keep_tests(self) -> bool:
        """The original tests fail in a mode that promises to keep them green."""
        return bool(self.changed_tests) and "baseline" in self.mode.steps

    def proof(self, tree: str) -> Proof:
        """What backs exactly the content ``tree``."""
        tests = (
            self.verification is not None
            and self.verified_tree == tree
            and self.verification.proven
            and not self.tests_missing
            and not self.leans_on
        )
        review = self.review is not None and self.reviewed_tree == tree and _answered(self.review)
        if tests and self.changed_tests:
            return "tests-changed"
        if tests:
            return "tests+review" if review else "tests"
        return "review" if review else "none"


def _failed_names(result: VerifyResult) -> str:
    return _names([failure.test for failure in result.failures] or result.failed)


def _names(paths: Sequence[str]) -> str:
    """A few file names for a person: an agent chose them."""
    more = f" and {len(paths) - 5} more" if len(paths) > 5 else ""
    return ", ".join(guard.visible(path) for path in paths[:5]) + more


def _how_to_check(checks: Sequence[Check], workspace: Workspace | None) -> str:
    """The exact commands: an agent that has to guess them tests with another Python, or
    not at all (live run, 2026-12-23)."""
    lines = [CHECKS]
    for check in checks:
        lines.append(
            f"  {show_command(check.argv)}" + (f"   (in {check.cwd})" if check.cwd else "")
        )
        if workspace is not None and is_pytest(check.argv):
            path = python_path(workspace.path / check.cwd)
            lines.append(f"    with the environment variable PYTHONPATH={path}")
    return "\n".join(lines)


def _what_failed(result: VerifyResult, inherited: Collection[Failure] = ()) -> str:
    """For a repair: the failed tests with their traces if pytest told them all, else the log.
    Tests that are not the worker's fault are only named."""
    if not result.explained:
        return data_block("TEST-LOG", result.log)
    text = data_block("FAILED-TESTS", describe(f for f in result.failures if f not in inherited))
    if inherited:
        text += "\n\nThese failed before you started, too. Leave them alone:\n"
        text += data_block("FAILED-BEFORE", "\n".join(sorted(f.test for f in inherited)))
    return text


def _as_red(again: VerifyResult, inherited: Collection[Failure]) -> bool:
    """Whether another run fails only with the tests that failed before the run and still do:
    neither a new failure nor an old one that an edit made pass."""
    return again.explained and all(any(map(x.same_as, inherited)) for x in again.failures)


async def _known(result: VerifyResult) -> VerifyResult:
    return result


def _known_failures(base: VerifyResult | None) -> list[str]:
    """What a worker should know about checks that were red before it started."""
    if base is None or base.passed or base.nothing_ran:
        return []
    if base.explained:
        return [FAILED_BEFORE, data_block("FAILED-BEFORE", describe(base.failures))]
    return [RED_BEFORE, data_block("LOG-BEFORE", base.log[-4000:])]


def _pool(role: RoleSpec) -> tuple[str, str]:
    return role.provider, pool_of(role.with_defaults())


def _usable(decision: RouteDecision, without: Collection[tuple[str, str]]) -> RoleSpec | None:
    """The best agent of ``decision`` on none of the quota pools ``without``."""
    ranked = (item.role for item in decision.ranked if _pool(item.role) not in without)
    return next(ranked, None)


def _other_agent(
    router: Router,
    role_name: str,
    failed: RoleSpec,
    *,
    avoid: Collection[str] = (),
    without: Collection[tuple[str, str]] = (),
) -> RoleSpec | None:
    """Who can play ``role_name`` in place of ``failed``: never from its quota pool, from one of
    ``without`` or from the vendors to ``avoid``, and another vendor before another pool of the
    same one."""
    decision = router.decide(role_name, exclude_vendors=avoid, unpinned=True)
    used = {_pool(failed), *without}
    others = [item.role for item in decision.ranked if _pool(item.role) not in used]
    return min(others, key=lambda role: role.vendor == failed.vendor, default=None)


def _answered(review: ReviewReport) -> bool:
    return any(outcome.review is not None for outcome in review.outcomes)


class RunEngine:
    def __init__(
        self,
        settings: Settings,
        providers: Mapping[ProviderName, Provider],
        store: StateStore,
        *,
        emit: Emit = lambda _line: None,
        confirm: Confirm | None = None,
        strategy: Strategy | None = None,
        load: ProviderLoad | None = None,
        approve_plan: ApprovePlan | None = None,
        repair_note: RepairNote | None = None,
        decider: Decider | None = None,
        on_event: Publish = no_events,
    ) -> None:
        self.settings = settings
        self.providers = providers
        self.store = store
        self.emit = emit
        if decider is not None and (confirm or approve_plan or repair_note):
            raise ValueError("pass either a decider or the callbacks, not both")
        #: Where a person takes part: confirmations, the plan gate, repair notes.
        #: Typed events for a window or an MCP client (``orchestra.events``).
        self.on_event = on_event
        base = decider or CallbackDecider(confirm, approve_plan, repair_note)
        self.decider: Decider = ObservedDecider.around(base, self._publish)
        self.strategy = strategy
        #: Shared by parallel runs: busy providers rank lower, see ``routing.load``.
        self.load = load
        #: How often a running run checks for ``orchestra cancel`` (seconds).
        self.cancel_poll_s = 1.0
        #: How long a worker waits for the checks of the old code. With a slow suite it starts
        #: without their result, which then only counts if its own checks are red.
        self.base_wait_s = 120.0
        #: ``git worktree add`` takes repository-wide locks; parallel runs take turns.
        self._worktree_lock = asyncio.Lock()

    # ------------------------------------------------------------- public
    async def run(
        self,
        mode_name: str,
        task: str,
        cwd: Path,
        *,
        dry_run: bool = False,
        worker: RoleSpec | None = None,
        plan: Plan | None = None,
        review: bool = True,
        hint: str = "",
        handoff: bool | None = None,
        parent: int | None = None,
    ) -> RunReport:
        """One run. A race passes its racer as ``worker``, the shared ``plan`` and
        ``review=False`` (the race's tests and blind judge replace the critic); the
        escalation ladder passes its rung's worker, the shared plan and, as ``hint``,
        what went wrong on the rung below. Both pass ``handoff=False``: they change the
        agent themselves; ``None`` follows ``verify.handoff``. Both also pass their own
        run id as ``parent``: ``orchestra cancel`` on it stops this run too."""
        mode = get_mode(self.settings, mode_name)
        router = await autoroute.make_router(
            self.settings, self.providers, self.store, self.strategy, load=self.load
        )
        roles = self.pick_roles(
            router, mode, worker=worker, planned=plan is not None, review=review
        )
        with self._busy(roles):
            return await self._start(
                mode,
                mode_name,
                task,
                cwd,
                roles,
                dry_run=dry_run,
                plan=plan,
                hint=hint,
                handoff=self.settings.verify.handoff if handoff is None else handoff,
                parent=parent,
            )

    async def plan_only(
        self, run_id: int, mode: ModeSpec, task: str, cwd: Path, planner: RoleSpec
    ) -> tuple[Plan | None, str]:
        """Run the ``plan`` step alone, read-only in ``cwd`` (a race shares one plan).

        ``orchestra cancel`` on ``run_id`` stops it too: the result is then no plan."""
        ctx = _Context(run_id, mode, task, cwd, {"planner": planner})
        try:
            if mode.writes:  # the runs that follow would all stop there, after this call
                repo = await repo_root(cwd)
                await project.check_files(repo, self.settings.project(repo).files)
            with ctx.held:
                finished, outcome = await self._cancellable(run_id, self._plan(ctx))
        except OrchestraError as exc:
            return None, str(exc)
        if not finished or outcome is None:
            return None, "cancelled by 'orchestra cancel'"
        return ctx.plan, outcome[1]

    async def _start(
        self,
        mode: ModeSpec,
        mode_name: str,
        task: str,
        cwd: Path,
        roles: dict[str, RoleSpec],
        *,
        dry_run: bool,
        plan: Plan | None = None,
        hint: str = "",
        handoff: bool = True,
        parent: int | None = None,
    ) -> RunReport:
        report = RunReport(
            None,
            mode_name,
            task,
            "dry-run",
            roles={name: str(role) for name, role in roles.items()},
        )
        repo = await repo_root(cwd) if mode.writes else cwd
        commands = await self._commands(repo, repo)
        if dry_run:
            report.steps = [StepLog(kind, "planned") for kind in mode.steps]
            report.notes += await self._outlook(repo, commands, writes=mode.writes)
            if mode.writes:
                report.branch = f"orchestra/<id>-{slugify(task)}"
            return report
        run_id = self.open_run(f"run:{mode_name}", parent=parent)
        meta = {
            "mode": mode_name,
            "task": task,
            "cwd": str(cwd),
            "repo": str(repo),
            **{f"role.{name}": str(role) for name, role in roles.items()},
        }
        for key, value in meta.items():
            self.store.set_meta(run_id, key, value)
        ctx = _Context(run_id, mode, task, cwd, roles, plan=plan, hint=hint, handoff=handoff)
        ctx.project = self.settings.project(repo)
        self.store.set_meta(run_id, "handoff.allowed", "1" if handoff else "0")
        if hint:
            self.store.set_meta(run_id, "hint", hint)
        if plan is not None and "plan" in mode.steps:
            self.store.set_meta(run_id, "plan", plan.model_dump_json())
            self._set_step(run_id, mode.steps.index("plan"), "plan", "done", "shared plan")
        if plan is not None and self.decider.gates_plan:
            # a shared plan passed the gate once, under the race or ladder (plan_only)
            self.store.set_meta(run_id, "plan.approved", "1")
        try:
            if mode.writes:
                if await has_uncommitted_changes(repo):
                    report.notes.append("uncommitted changes are NOT included (worktree from HEAD)")
                root = self.settings.resolved_state_dir() / "worktrees"
                async with self._worktree_lock:
                    ctx.workspace = await create_workspace(repo, root, run_id, task)
                for key, value in (
                    ("worktree", str(ctx.workspace.path)),
                    ("worktree.real", str(ctx.workspace.real or "")),
                    ("branch", ctx.workspace.branch),
                    ("base", ctx.workspace.base),
                    ("gitdir", str(ctx.workspace.gitdir or "")),
                ):
                    self.store.set_meta(run_id, key, value)
                ctx.checks = await self._commands(ctx.workspace.path, repo)
                self.store.set_meta(run_id, "checks", json.dumps([c.dump() for c in ctx.checks]))
            return await self._execute(ctx, report)
        except Exception:
            self._close_if_open(run_id)
            raise

    async def _outlook(self, repo: Path, commands: list[Check], *, writes: bool) -> list[str]:
        """What a dry run says about the checks and the worktree."""
        notes = ["verify: " + (" && ".join(check.name for check in commands) or "none")]
        own = self.settings.project(repo)
        if own.setup:
            names = " && ".join(check.name for check in project.checks(own.setup))
            notes.append(f"setup of every worktree: {names}")
        if own.files:
            notes.append(f"copied to every worktree: {_names(own.files)}")
        if writes and await has_uncommitted_changes(repo):
            notes.append("uncommitted changes are NOT included (worktree from HEAD)")
        return notes

    def _close_if_open(self, run_id: int) -> None:
        """An error escaped the steps (worktree, a declined --confirm, commit): the run
        must not stay ``running`` forever (audit R4)."""
        with contextlib.suppress(Exception):
            if self.store.run_status(run_id) == "running":
                self.store.close_run(run_id, "failed")
                self._publish(RunFinished(run_id, "failed"))

    async def resume(self, run_id: int) -> RunReport:
        meta = self.store.meta(run_id)
        if not meta.get("mode"):
            raise OrchestraError(f"run {run_id} has no checkpoint to resume")
        found = self.store.get_run(run_id)
        if not found.mode.startswith("run:"):
            kind = found.mode.split(":", 1)[0]
            raise OrchestraError(
                f"run {run_id} is a {kind}; resume its own runs instead "
                f"(orchestra logs {run_id} lists them)"
            )
        if found.status == "done":
            raise OrchestraError(f"run {run_id} is already done; nothing to resume")
        if busy := self.store.claim(run_id):
            raise OrchestraError(
                f"run {run_id} is still running in process {busy[0]}; "
                f"stop it first with 'orchestra cancel {run_id}'"
            )
        mode = get_mode(self.settings, meta["mode"])
        roles = {
            key.removeprefix("role."): parse_role(value)
            for key, value in meta.items()
            if key.startswith("role.") and value  # empty: a critic dropped before 9b1ed38
        }
        ctx = _Context(
            run_id,
            mode,
            meta["task"],
            Path(meta["cwd"]),
            roles,
            fixes=int(meta.get("fixes", "0")),
            hint=meta.get("hint", ""),
            handoff=meta.get("handoff.allowed", "1") == "1",
            handoff_note=meta.get("handoff.note", ""),
            critic_replaced="critic.replaced" in meta,
            blocked=meta.get("review.blocked") == "1",
        )
        if "handoff.at" in meta:
            ctx.handoff_at = int(meta["handoff.at"])
        if "worktree" in meta:
            ctx.workspace = Workspace(
                Path(meta["repo"]),
                Path(meta["worktree"]),
                meta["branch"],
                meta["base"],
                # found from the repository side when the worktree was created
                Path(meta["gitdir"]) if meta.get("gitdir") else None,
                Path(meta["worktree.real"]) if meta.get("worktree.real") else None,
            )
            refuse_moved(ctx.workspace)
            ctx.project = self.settings.project(ctx.workspace.repo)
            # checks that the user has named since then replace the ones found at the start
            ctx.checks = project.configured(self.settings, ctx.workspace.repo) or (
                [Check.load(item) for item in json.loads(meta["checks"])]
                if "checks" in meta
                else await self._commands(ctx.workspace.repo, ctx.workspace.repo)
            )
            ctx.ran_before = json.loads(meta.get("checks.before", "{}"))
            private = tuple(json.loads(meta.get("private", "[]")))
            ctx.workspace = replace(ctx.workspace, private=private)
            if "prepared" in meta:  # what was installed then came from the code of that time
                ctx.setup_tree = ctx.workspace.base
                ctx.setup_broken = meta.get("setup.broken") == "1"
        if "repro.lock" in meta:
            stored = json.loads(meta["repro.lock"])
            ctx.lock = _Lock(stored["tree"], tuple(stored["files"]), tuple(stored["loose"]))
        if "plan" in meta:
            ctx.plan = Plan.model_validate_json(meta["plan"])
        report = RunReport(
            run_id,
            meta["mode"],
            meta["task"],
            "failed",
            roles={name: str(role) for name, role in roles.items()},
        )
        report.notes.append(f"resumed run {run_id}")
        ctx.report = report
        with self._busy(roles):
            try:
                await self._refuse_closed_pools(ctx)
                return await self._execute(ctx, report)
            except Exception:
                self._close_if_open(run_id)
                raise

    async def _refuse_closed_pools(self, ctx: _Context) -> None:
        """A resumed run must not go on with an agent that the router would refuse today: its
        limit may be spent, your reserve reached, or paid credits switched on since."""
        done = {kind for _, kind, status, _ in self.store.steps(ctx.run_id) if status == "done"}
        router = await autoroute.make_router(
            self.settings, self.providers, self.store, self.strategy, load=self.load
        )
        over = {"planner": "plan", "scout": "research"}
        for name, role in list(ctx.roles.items()):
            view = router.pools.get(_pool(role))
            if view is None or view.state != "blocked" or over.get(name) in done:
                continue
            fresh = None
            if name == "worker" and ctx.handoff:
                fresh = self._next_worker(ctx, router, role, stuck=False)
            elif name != "worker":
                worker = ctx.roles.get("worker")
                avoid = {worker.vendor} if worker and name == "critic" else set()
                fresh = _other_agent(router, name, role, avoid=avoid)
            if fresh is None:
                raise NoAgentError(
                    f"{name} {role}: pool {view.pool} blocked: {view.reason}; resume the run later",
                    parked=True,
                )
            self._assign(ctx, name, fresh)
            ctx.note(f"{name} {role} is not available ({view.reason}); {fresh} took over")

    def _busy(self, roles: Mapping[str, RoleSpec]) -> contextlib.AbstractContextManager[None]:
        """Count the run's providers as busy; entered right after routing, before any await."""
        if self.load is None:
            return contextlib.nullcontext()
        return self.load.hold({role.provider for role in roles.values()})

    # ---------------------------------------------------------- internals
    def pick_roles(
        self,
        router: Router,
        mode: ModeSpec,
        *,
        worker: RoleSpec | None = None,
        planned: bool = False,
        review: bool = True,
    ) -> dict[str, RoleSpec]:
        """The agent for every role ``mode`` needs (also used by ``--estimate``)."""
        roles: dict[str, RoleSpec] = {}
        needs = set(mode.steps)
        if "plan" in needs and not planned:
            roles["planner"] = autoroute.pick_one(router, "planner")
        if "research" in needs:
            roles["scout"] = autoroute.pick_one(router, "scout")
        if needs & WORK_STEPS:
            roles["worker"] = worker or autoroute.pick_one(router, "worker")
        if review and "review" in needs and self.settings.verify.critic != "never":
            author = roles.get("worker")
            exclude = {author.vendor} if author else set()
            roles["critic"] = autoroute.pick_one(router, "critic", exclude_vendors=exclude)
        return roles

    async def _commands(self, workspace_path: Path, repo: Path) -> list[Check]:
        return await project.find_checks(self.settings, workspace_path, repo)

    async def _prepare(self, ctx: _Context, workspace: Workspace) -> None:
        """Give the new worktree what the checks need and git does not record. It happens
        before the first agent is asked: a setup that fails must not cost quota. A run whose
        setup failed, or that got a profile later, does it on ``--resume``."""
        meta = self.store.meta(ctx.run_id)
        if "prepared" in meta:
            return
        await project.check_files(workspace.repo, ctx.project.files)
        # what an earlier try copied stays out of every diff, whatever the profile says now
        private = tuple(sorted({*workspace.private, *ctx.project.files}))
        ctx.workspace = workspace = replace(workspace, private=private)
        self.store.set_meta(ctx.run_id, "private", json.dumps(private))
        await asyncio.to_thread(project.bring, workspace, ctx.project.files, workspace.path)
        if ctx.project.setup:
            await self._first_setup(ctx, workspace, meta.get("setup.before"))
        self.store.set_meta(ctx.run_id, "prepared", "1")

    async def _first_setup(self, ctx: _Context, workspace: Workspace, before: str | None) -> None:
        """Run the setup. It may not change what git records: that would look like the work of
        an agent. ``before`` is the content from before a try that did not come to its end."""
        names = " && ".join(check.name for check in self._setup(ctx))
        question = f"Run the setup of this project in {workspace.path}: {names}?"
        if not await self._confirmed(ctx, "verify", str(workspace.path), question):
            raise OrchestraError("stopped: setup not confirmed")
        if before is None:
            before = await workspace_tree(workspace)
            self.store.set_meta(ctx.run_id, "setup.before", before)
        await return_to(workspace, before)
        self._say(ctx, f"[setup] {names}")
        failure = await self._set_up(ctx, workspace.path)
        after = await return_to(workspace, before)
        if failure is not None:
            raise OrchestraError(f"the setup of this project failed:\n{failure.log[-2000:]}")
        if after is not None:
            old, new = await tree_entries(workspace, before), await tree_entries(workspace, after)
            changed = sorted({path for path, _ in old.items() ^ new.items()})
            raise OrchestraError(
                f"the setup of this project changed files that git would commit: "
                f"{_names(changed)}. Add them to .gitignore, or use a command that leaves "
                "recorded files alone (npm ci)"
            )
        ctx.setup_tree = before

    @staticmethod
    def _setup(ctx: _Context) -> list[Check]:
        return project.checks(ctx.project.setup)

    async def _set_up(self, ctx: _Context, path: Path) -> VerifyResult | None:
        assert ctx.workspace is not None  # noqa: S101 - only called for writing modes
        roots = (ctx.workspace.repo, ctx.workspace.path, path)
        limit = self.settings.verify.timeout_s
        return await set_up(path, self._setup(ctx), timeout_s=limit, forbidden_roots=roots)

    def _publish(self, payload: Payload) -> None:
        """Hand an event to the host; a failing host never breaks the run."""
        with contextlib.suppress(Exception):
            self.on_event(payload)

    def open_run(self, mode_label: str, *, parent: int | None = None) -> int:
        """Record a new run (``run:``, ``race:`` or ``escalate:``) and announce it."""
        run_id = self.store.start_run(mode_label)
        if parent is not None:
            self.store.set_meta(run_id, PARENT_KEY, str(parent))
        self._publish(RunStarted(run_id, mode_label, parent))
        return run_id

    def finish(self, run_id: int, status: str) -> None:
        """Record a run's final status and announce it."""
        self.store.finish_run(run_id, status)
        self._publish(RunFinished(run_id, status))

    def _set_step(self, run_id: int, idx: int, kind: str, status: str, detail: str = "") -> None:
        self.store.set_step(run_id, idx, kind, status, detail)
        self._publish(StepChanged(run_id, idx, kind, status, detail))

    def _say(self, ctx: _Context, line: str) -> None:
        """A progress line: on the terminal and in the run's log (``orchestra logs``)."""
        self.emit(line)
        self.store.add_event(ctx.run_id, line)
        self._publish(Line(ctx.run_id, line))

    def _tee_progress(self, run_id: int) -> progress.ProgressFn:
        """Agent activity goes on to the terminal as before and into the run's log."""
        outer = progress.current()

        def report(who: str, text: str) -> None:
            if outer is not None:
                outer(who, text)
            self.store.add_event(run_id, f"    {who}: {progress.clean(text, 200)}")
            self._publish(Activity(run_id, who, text))

        return report

    async def _watch_cancel(self, run_id: int) -> None:
        """Return once ``orchestra cancel`` asked to stop this run or its parent."""
        while not self.store.cancel_requested(run_id):
            await asyncio.sleep(self.cancel_poll_s)

    async def _cancellable(
        self, run_id: int, work: Coroutine[Any, Any, _T]
    ) -> tuple[bool, _T | None]:
        """Run ``work`` until it ends or ``orchestra cancel`` asks to stop ``run_id``.

        Returns ``(True, result)``, or ``(False, None)`` after a cancel; the agent's
        process tree dies with the cancelled task (its Job Object closes). Progress of
        the work also goes to the run's log."""
        with progress.reporting(self._tee_progress(run_id)):
            task = asyncio.create_task(work)
        watcher = asyncio.create_task(self._watch_cancel(run_id))
        try:
            await asyncio.wait({task, watcher}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for pending in (watcher, task):
                if not pending.done():
                    pending.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await pending
        if task.cancelled():
            return False, None
        return True, task.result()

    async def _execute(self, ctx: _Context, report: RunReport) -> RunReport:
        """Run the steps while watching for ``orchestra cancel``.

        A cancel stops the steps at once: the running agent's process tree is killed
        (its Job Object closes), the run becomes ``cancelled`` and the worktree stays,
        so ``--resume`` can continue it."""
        report.run_id = ctx.run_id
        ctx.report = report
        with ctx.held:
            try:
                finished, result = await self._cancellable(ctx.run_id, self._run_steps(ctx, report))
            finally:
                if ctx.base_check is not None:
                    ctx.base_check.cancel()  # does nothing to one that is done
                    await asyncio.gather(ctx.base_check, return_exceptions=True)
        if finished and result is not None:
            return result
        report.plan, report.review, report.verification = ctx.plan, ctx.review, ctx.verification
        report.status = "cancelled"
        report.notes.append("cancelled by 'orchestra cancel'; the worktree is kept for --resume")
        self._keep_evidence(ctx, report)
        self._say(ctx, "cancelled")  # before the status: `logs --follow` stops on it
        self.store.mark_cancelled(ctx.run_id)
        self._publish(RunFinished(ctx.run_id, "cancelled"))
        return report

    def _keep_evidence(self, ctx: _Context, report: RunReport) -> None:
        """Record what the checks and the critic said, for ``orchestra report``."""
        base = None
        if ctx.base_check is not None and ctx.base_check.done() and not ctx.base_check.cancelled():
            base = None if ctx.base_check.exception() else ctx.base_check.result()
        critics, findings = evidence.of_review(ctx.review)
        known = [*ctx.checks, *ctx.later_checks, *self._setup(ctx)]
        found = evidence.Evidence(
            before=evidence.Checked.of(base, known) if base else None,
            after=evidence.Checked.of(ctx.verification, known) if ctx.verification else None,
            original=evidence.Checked.of(ctx.original, known) if ctx.original else None,
            changed_tests=ctx.changed_tests,
            leans_on=ctx.leans_on,
            failed_before=ctx.failed_before,
            critics=critics,
            review_is_current=ctx.reviewed_tree is not None
            and ctx.reviewed_at == ctx.edits
            and ctx.committed_tree in (None, ctx.reviewed_tree),
            findings=findings,
            unseen=ctx.review.unseen if ctx.review else (),
            notes=evidence.texts(report.notes, known),
            risks=evidence.texts(report.risks, known) if report.held else (),
        )
        evidence.save(self.store, ctx.run_id, found)

    async def _run_steps(self, ctx: _Context, report: RunReport) -> RunReport:
        if ctx.workspace:
            report.branch, report.worktree = ctx.workspace.branch, str(ctx.workspace.path)
            await self._prepare(ctx, ctx.workspace)
        if (
            self.decider.gates_plan
            and ctx.plan is not None
            and "plan" in ctx.mode.steps
            and self.store.meta(ctx.run_id).get("plan.approved") != "1"
        ):
            # resumed with --approve-plan past a plan nobody approved (audit R7)
            index = ctx.mode.steps.index("plan")
            ok, detail = await self._plan(ctx, start=ctx.plan)
            self._set_step(ctx.run_id, index, "plan", "done" if ok else "failed", detail)
            if not ok:
                report.steps.append(StepLog("plan", "failed", detail))
                report.plan, report.status = ctx.plan, "failed"
                self.finish(ctx.run_id, "failed")
                return report
        done = {idx for idx, _kind, status, _ in self.store.steps(ctx.run_id) if status == "done"}
        total = len(ctx.mode.steps)
        first = next((kind for idx, kind in enumerate(ctx.mode.steps) if idx not in done), None)
        if (
            first in ("plan", "repro")  # an agent is busy for a while, and the rest will ask
            and not self.decider.confirms
            and PARENT_KEY not in self.store.meta(ctx.run_id)  # racers would all do the same
        ):
            self._check_base(ctx)
        ok = True
        for idx, kind in enumerate(ctx.mode.steps):
            if idx in done:
                report.steps.append(StepLog(kind, "done", "(checkpoint)"))
                continue
            self._say(ctx, f"[{idx + 1}/{total}] {kind} …")
            self._set_step(ctx.run_id, idx, kind, "running")
            try:
                ok, detail = await self._step(kind, ctx, report)
            except OrchestraError as exc:
                ok, detail = False, str(exc)
            self._set_step(ctx.run_id, idx, kind, "done" if ok else "failed", detail[:2000])
            report.steps.append(StepLog(kind, "done" if ok else "failed", detail))
            self._say(
                ctx, f"[{idx + 1}/{total}] {kind}: {'ok' if ok else 'FAILED'} — {detail[:200]}"
            )
            if not ok:
                break
        if ok and ctx.workspace is not None:
            ok = await self._deliver(ctx, report)
        report.plan, report.review, report.verification = ctx.plan, ctx.review, ctx.verification
        report.status = "done" if ok else "failed"
        self._keep_evidence(ctx, report)
        self.finish(ctx.run_id, report.status)
        return report

    async def _deliver(self, ctx: _Context, report: RunReport) -> bool:
        """Repair until the checks and the critic are content, commit, and say what backs
        the result."""
        # Resumed past the checks: their results lived only in the stopped process.
        # Never commit what this process has not verified.
        if "verify" in ctx.mode.steps and ctx.verified_at != ctx.edits:
            await self._verify_step("verify", ctx)
        if "review" in ctx.mode.steps and ctx.reviewed_at != ctx.edits:
            ok, detail = await self._review(ctx, report)
            if not ok:
                report.notes.append(detail)
                return False
        return await self._repair_loop(ctx, report) and await self._commit(ctx, report)

    async def _step(self, kind: str, ctx: _Context, report: RunReport) -> tuple[bool, str]:
        if kind == "plan":
            return await self._plan(ctx)
        if kind == "research":
            return await self._research(ctx, report)
        if kind in ("baseline", "verify", "expect-fail"):
            return await self._verify_step(kind, ctx)
        if kind == "review":
            return await self._review(ctx, report)
        ok, detail = await self._work(kind, ctx)
        if ok and kind == "repro" and ctx.workspace is not None:
            return await self._lock_reproduction(ctx, ctx.workspace, detail)
        return ok, detail

    async def _lock_reproduction(
        self, ctx: _Context, workspace: Workspace, detail: str
    ) -> tuple[bool, str]:
        """Remember the new test, so that the fix cannot weaken it.

        Changes to other files are undone: the test has to fail with the code as it was."""
        changes = await tree_changes(workspace, await workspace_tree(workspace))
        written = [change.path for change in changes if not change.deleted]
        files = [path for path in written if scope.is_test(path)]
        loose: list[str] = []
        if not files:  # an unusual layout: a new file is the test, an old one is mixed
            old = await tree_entries(workspace, workspace.base)
            files = [path for path in written if path not in old]
            loose = [path for path in written if path in old]
        extra = [change.path for change in changes if change.path not in {*files, *loose}]
        if extra:
            await undo(workspace, extra)
            self._say(ctx, f"    undone, not part of the test: {_names(extra)}")
        if not files and not loose:
            return False, "the worker wrote no test"
        ctx.lock = _Lock(await workspace_tree(workspace), tuple(files), tuple(loose))
        self.store.set_meta(ctx.run_id, "repro.lock", json.dumps(asdict(ctx.lock)))
        if files:
            self._say(ctx, f"    locked: {_names(files)}")
        return True, detail

    async def _restore_reproduction(self, ctx: _Context, workspace: Workspace) -> None:
        """Undo edits of the locked test. What was there stays readable in git."""
        if ctx.lock is None or not ctx.lock.files:
            return
        edited = await workspace_tree(workspace)
        changed = await self._differs(workspace, ctx.lock.tree, edited, ctx.lock.files)
        await put_back(workspace, ctx.lock.tree, ctx.lock.files)
        if changed:
            self._say(
                ctx, f"    locked test put back: {_names(changed)} (the edit: git tree {edited})"
            )

    @staticmethod
    async def _differs(
        workspace: Workspace, before: str, after: str, paths: Sequence[str]
    ) -> list[str]:
        old, new = await tree_entries(workspace, before), await tree_entries(workspace, after)
        return [path for path in paths if old.get(path) != new.get(path)]

    def _check_base(self, ctx: _Context) -> None:
        """Start the checks on the code from before the run, in a worktree of their own."""
        if ctx.base_check is None and ctx.workspace is not None and ctx.checks:
            work = self._verify_copy(ctx, ctx.workspace, None, ctx.checks)
            ctx.base_check = asyncio.create_task(work)

    async def _base(self, ctx: _Context, *, wait_s: float | None = None) -> VerifyResult | None:
        """What the checks said about the code from before the run, if they could say it (in
        time)."""
        self._check_base(ctx)
        if ctx.base_check is None:
            return None
        await asyncio.wait({ctx.base_check}, timeout=wait_s)
        if not ctx.base_check.done():
            self._say(ctx, "    the old code is still being checked: going on without the result")
            return None
        try:
            base = await ctx.base_check
        except OrchestraError as exc:
            self._say(ctx, f"    the checks did not run on the code from before: {exc}")
            return None
        if base.broken or set(base.commands) != {check.name for check in ctx.checks}:
            return None  # no runner, or the setup of the project failed there
        return base

    def _workdir(self, ctx: _Context) -> Path:
        return ctx.workspace.path if ctx.workspace else ctx.cwd

    async def _agent(
        self,
        role_name: str,
        ctx: _Context,
        prompt: str,
        *,
        access: Access = "read-only",
        shape: type[BaseModel] | None = None,
    ) -> TaskResult:
        """One step of one agent. A passing error gets one more try, then the step goes, once,
        to another agent, which keeps the role for the rest of the run.

        ``shape`` is the answer to insist on: a malformed one is an error too. The critic
        has rules of its own (:meth:`_spare_critic`)."""
        workspace = ctx.workspace if access == "workspace-write" else None
        before = await workspace_tree(workspace) if workspace else ""
        result = await self._call(role_name, ctx, prompt, access=access, shape=shape)
        if result.error in PASSING_ERRORS:
            self._say(ctx, f"    {ctx.roles[role_name]} failed ({result.error}) — once more")
            again = f"{prompt}\n\n{INTERRUPTED.format(result.error)}" if workspace else prompt
            result = await self._call(role_name, ctx, again, access=access, shape=shape)
        if result.ok or result.error == "policy":
            return result
        why = f"{result.error}: {' '.join((result.error_message or '').split())[:200]}"
        if await self._replace(role_name, ctx, why, spent=result.error in SPENT_ERRORS) is None:
            return result
        # Half an edit is nobody's work: the next agent would answer for it, and the critic
        # could be of the vendor that wrote it.
        if workspace and (undone := await return_to(workspace, before)):
            self._say(ctx, f"    its half-done edits are undone (git tree {undone} keeps them)")
        return await self._call(role_name, ctx, prompt, access=access, shape=shape)

    async def _call(
        self,
        role_name: str,
        ctx: _Context,
        prompt: str,
        *,
        access: Access,
        shape: type[BaseModel] | None,
    ) -> TaskResult:
        role = ctx.roles[role_name]
        provider = provider_for(self.providers, role)
        request = TaskRequest(
            prompt=prompt,
            cwd=self._workdir(ctx),
            model=role.model,
            effort=role.effort,
            access=access,
            json_schema=strict_json_schema(shape) if shape is not None else None,
        )
        result = await call(provider, request)
        if shape is not None:  # an answer in another form is no success in the history either
            result = checked(shape, result)[1]
        service.make_recorder(self.store, ctx.run_id)(role_name, provider, request, result)
        return result

    async def _replace(
        self, role_name: str, ctx: _Context, why: str, *, spent: bool = False
    ) -> RoleSpec | None:
        """Another agent in place of one that failed: on another quota pool, and from another
        vendor if there is one. ``None``: nobody is left, or the worker must not change
        (a race and the ladder do that themselves)."""
        failed = ctx.roles[role_name]
        out = ctx.gave_up.setdefault(role_name, set())
        out.add(_pool(failed))
        if spent:
            ctx.down.add(_pool(failed))
            service.forget_quota(failed.provider)
        if role_name == "worker" and not ctx.handoff:
            return None
        # A fresh router: the failure may have been this pool's limit.
        router = await autoroute.make_router(
            self.settings, self.providers, self.store, self.strategy, load=self.load
        )
        if role_name == "worker":
            fresh = self._next_worker(ctx, router, failed, stuck=False)
        else:
            fresh = _other_agent(router, role_name, failed, without=out)
        if fresh is None:
            ctx.note(f"{role_name} {failed} failed ({why}) and nobody could take over")
            return None
        self._assign(ctx, role_name, fresh)
        ctx.note(f"{role_name} {failed} failed ({why}); {fresh} took over")
        self._say(ctx, f"    {failed} failed ({why}) — {fresh} takes over as {role_name}")
        if role_name == "worker":
            await self._allow_edits(ctx, f"instead of {failed}")
        return fresh

    def _assign(self, ctx: _Context, role_name: str, role: RoleSpec) -> None:
        """Give a role to another agent, also for ``--resume`` and for what a person sees."""
        old, ctx.roles[role_name] = ctx.roles.get(role_name), role
        self.store.set_meta(ctx.run_id, f"role.{role_name}", str(role))
        if ctx.report is not None:
            ctx.report.roles[role_name] = str(role)
        if role_name == "worker" and old is not None:  # its edits may be in the commit
            before = self.store.meta(ctx.run_id).get("worker.before")
            names = f"{before}, {old}" if before else str(old)
            self.store.set_meta(ctx.run_id, "worker.before", names)
        if self.load is not None:
            ctx.held.enter_context(self.load.hold({role.provider}))

    def _next_worker(
        self, ctx: _Context, router: Router, old: RoleSpec, *, stuck: bool
    ) -> RoleSpec | None:
        """Who can go on in place of the worker ``old``, once a critic may review it.

        The new worker should differ from the critic too, so the review stays
        independent; failing that, the critic is re-picked from a vendor other than the
        new worker's. With no such critic there is no new worker: the review gate is never
        dropped to make room for one. Tier lists only (no paid overflow)."""
        critic = ctx.roles.get("critic")
        reviewer = {critic.vendor} if critic else set()
        searches = [{old.vendor} | reviewer, {old.vendor}]
        if not stuck:  # nothing is wrong with the vendor's other models
            searches.insert(1, reviewer)
        out = ctx.down | ctx.gave_up.get("worker", set()) | {_pool(old)}
        for avoid in searches:
            decision = router.decide("worker", exclude_vendors=avoid, unpinned=True)
            fresh = _usable(decision, out)
            if fresh is not None:
                break
        else:
            ctx.note(
                "no worker of another vendor to take over: " + autoroute.explain_empty(decision)
            )
            return None
        if critic is not None and critic.vendor == fresh.vendor:
            # rather nobody who wrote a part of the change; ADR 0015 names what is left
            again = router.decide(
                "critic", exclude_vendors={fresh.vendor, old.vendor}, unpinned=True
            )
            other = _usable(again, ctx.down)
            if other is None:
                again = router.decide("critic", exclude_vendors={fresh.vendor}, unpinned=True)
                other = _usable(again, ctx.down)
            if other is None:
                ctx.note(
                    f"no handoff to {fresh}: no critic of another vendor could review it ("
                    + autoroute.explain_empty(again)
                    + ")"
                )
                return None
            self._assign(ctx, "critic", other)
        return fresh

    async def _plan(self, ctx: _Context, *, start: Plan | None = None) -> tuple[bool, str]:
        """Plan, then pass the gate; ``start`` gates a stored plan before any new one."""
        pending = start
        parts = [
            "You are the planner. Read the repository and plan the change; modify nothing. "
            f"{ctx.mode.instructions}",
            f"Task:\n{ctx.task}",
        ]
        revisions = 0
        while True:
            plan: Plan | None = pending
            pending = None
            if plan is None:
                result = await self._agent("planner", ctx, compose(*parts), shape=Plan)
                plan, result = checked(Plan, result)
                if plan is None:
                    return False, result.error_message or "no plan"
            ctx.plan = plan
            self.store.set_meta(ctx.run_id, "plan", plan.model_dump_json())
            summary = f"{len(plan.steps)} steps: {plan.summary}"
            if not self.decider.gates_plan:
                return True, summary
            decision = await self.decider.approve_plan(PlanReview(ctx.run_id, revisions, plan))
            if decision.action == "approve":
                self.store.set_meta(ctx.run_id, "plan.approved", "1")
                return True, f"approved; {summary}"
            if decision.action == "cancel":
                ctx.plan = None
                return False, "plan rejected by the user"
            note = decision.note.strip()
            if not note:
                raise OrchestraError("a plan revision needs a note: what should change?")
            revisions += 1
            if revisions > MAX_PLAN_REVISIONS:
                return False, f"plan not approved after {MAX_PLAN_REVISIONS} revisions"
            self.store.set_meta(ctx.run_id, f"plan.revision.{revisions}", note)
            self._say(ctx, f"    re-planning ({revisions}/{MAX_PLAN_REVISIONS}) …")
            # the person's own words, not untrusted data: plain text, not a DATA block
            parts = [
                *parts[:2],
                data_block("PREVIOUS-PLAN", plan.model_dump_json(indent=2)),
                f"The user reviewed this plan and asks for changes:\n{note}\n"
                "Produce the whole revised plan.",
            ]

    async def _confirmed(self, ctx: _Context, action: Action, target: str, question: str) -> bool:
        if action != "risky" and not self.decider.confirms:
            return True
        role = str(ctx.roles.get("worker", ""))
        return await self.decider.confirm(Confirmation(ctx.run_id, action, role, target, question))

    async def _research(self, ctx: _Context, report: RunReport) -> tuple[bool, str]:
        prompt = compose(
            "Answer the question from this repository's code. Modify nothing. Cite file:line "
            "references for every claim.",
            f"Question:\n{ctx.task}",
        )
        result = await self._agent("scout", ctx, prompt, shape=Research)
        research, result = checked(Research, result)
        if research is None:
            return False, result.error_message or "no answer"
        report.research = research
        return True, f"{len(research.references)} references ({research.confidence} confidence)"

    async def _work(self, kind: str, ctx: _Context, *, findings: str = "") -> tuple[bool, str]:
        if ctx.workspace is None:  # defence in depth: ModeSpec validation already forbids it
            raise OrchestraError(f"refusing step {kind!r}: writes happen only in a worktree")
        await self._allow_edits(ctx, kind)
        parts = self._worker_prompt(kind, ctx)
        if findings:
            parts += ["The previous attempt was rejected. Fix every problem below.", findings]
        elif kind != "repro" and ctx.base_check is not None:
            parts += _known_failures(await self._base(ctx, wait_s=self.base_wait_s))
        before = await workspace_diff(ctx.workspace)
        ctx.edits += 1
        first = ctx.roles["worker"]
        claim = ""
        for turn in range(2):
            for prompt in (parts, [*parts, NUDGE]):
                if prompt is not parts:
                    # The agent *said* it worked; the tree says otherwise. Claims have zero
                    # weight.
                    self._say(ctx, "    worker changed nothing — asking once more")
                result = await self._agent(
                    "worker", ctx, compose(*prompt), access="workspace-write"
                )
                if not result.ok:
                    return False, f"{result.error}: {result.error_message}"
                # editing only the locked test is no work
                await self._restore_reproduction(ctx, ctx.workspace)
                claim = result.text.strip().splitlines()[-1] if result.text.strip() else ""
                if await workspace_diff(ctx.workspace) != before:
                    return True, claim[:300] or "edited"
            # once; a worker that gets nowhere in a repair round is the handoff's business
            if turn or findings or ctx.roles["worker"] != first:
                break
            if await self._replace("worker", ctx, "it changed no file") is None:
                break
        said = f" (it claimed: {claim[:200]})" if claim else ""
        return False, f"the worker changed no file{said}"

    async def _allow_edits(self, ctx: _Context, why: str) -> None:
        """A person who confirms every step agrees to one worker, not to whoever comes next."""
        workdir = self._workdir(ctx)
        question = f"Let {ctx.roles['worker']} edit files in {workdir} ({why})?"
        if not await self._confirmed(ctx, "edit", str(workdir), question):
            raise OrchestraError("stopped: edit not confirmed")

    @staticmethod
    def _worker_prompt(kind: str, ctx: _Context) -> list[str]:
        parts = [
            f"You are the implementer. {ctx.mode.instructions}",
            WORKER_RULES,
            STEP_PROMPTS.get(kind, STEP_PROMPTS["implement"]),
            f"Task:\n{ctx.task}",
        ]
        if allowed := scope.of_steps(ctx.mode.steps):
            names = " and ".join(_SCOPE_NAMES[item] for item in sorted(allowed))
            parts.append(SCOPE_RULE.format(names))
        if ctx.checks and kind != "docs":
            parts.append(_how_to_check(ctx.checks, ctx.workspace))
        if ctx.lock is not None and ctx.lock.files:
            parts += [LOCKED, data_block("LOCKED-FILES", "\n".join(ctx.lock.files))]
        if ctx.plan is not None:
            parts.append(data_block("PLAN", ctx.plan.model_dump_json(indent=2)))
        if ctx.hint:
            parts.append(
                "A cheaper agent already tried this task and failed. Its log follows; "
                "do not repeat its mistakes."
            )
            parts.append(data_block("PREVIOUS-ATTEMPT", ctx.hint))
        if ctx.handoff_note:
            parts.append(
                "Another agent worked on this task and got stuck; you take over. Its changes "
                "are already in the working tree: keep what is right, undo what is wrong."
            )
            parts.append(data_block("STUCK-AGENT", ctx.handoff_note))
        return parts

    async def _verify_step(self, kind: str, ctx: _Context) -> tuple[bool, str]:
        if ctx.workspace is None:
            raise OrchestraError(f"refusing step {kind!r}: code runs only in a worktree")
        question = f"Run the verification commands on agent-written code in {ctx.workspace.path}?"
        if not await self._confirmed(ctx, "verify", str(ctx.workspace.path), question):
            raise OrchestraError("stopped: verification not confirmed")
        result = await self._run_checks(ctx, ctx.workspace, kind)
        if broken := result.broken:
            raise OrchestraError(
                f"the verification command cannot run: {broken}; install it there or set "
                "[verify] commands"
            )
        if kind == "expect-fail":
            return await self._reproduced(ctx, ctx.workspace, result)
        if kind == "baseline" and not result.skipped and not result.proven:
            if result.nothing_ran:
                return False, "no test ran; refactoring needs tests that pass before it"
            return False, "baseline is already failing; fix the tests before refactoring"
        # a failed `verify` is not fatal: the repair loop gets the log
        return True if kind == "verify" else result.passed, self._checks_detail(ctx, result)

    async def _reproduced(
        self, ctx: _Context, workspace: Workspace, result: VerifyResult
    ) -> tuple[bool, str]:
        """Whether the new test fails with the code as it was."""
        locked = ctx.lock.files if ctx.lock else ()
        only_pytest = all(is_pytest(x.argv) for x in ctx.checks if x.name in result.failed)
        why = ""
        if result.skipped:
            why = "no verification command; cannot prove the reproduction"
        elif result.no_tests:
            why = "no test ran, so nothing was reproduced"
        elif result.cut_short:
            why = "pytest was ended before it could finish, so nothing was reproduced"
        elif result.passed:
            why = "the new test passes — the bug was NOT reproduced"
        elif not result.failures and result.returncode in (3, 4) and only_pytest:
            why = "pytest could not start the tests, so nothing was reproduced"
        elif locked and result.failures and not await self._new_failures(ctx, workspace, result):
            # also if pytest could not go on: a new test that cannot be imported fails itself
            names = _failed_names(result)
            why = f"only other tests fail, so the bug was NOT reproduced: {names}"
        if why:
            return False, why
        for name in result.failed:
            self._remember(ctx, name, ran=True)  # from now on it has a test to run
        return True, "reproduction test fails as expected"

    async def _new_failures(
        self, ctx: _Context, workspace: Workspace, result: VerifyResult
    ) -> list[Failure]:
        """The failures in the locked reproduction that were not there before the run."""
        locked = ctx.lock.files if ctx.lock else ()
        new = [failure for failure in result.failures if failure.file in locked]
        known = await tree_entries(workspace, workspace.base)
        if any(failure.file in known for failure in new):  # an older test may fail there
            base = await self._base(ctx)
            old = {(failure.file, failure.test) for failure in base.failures} if base else set()
            new = [failure for failure in new if (failure.file, failure.test) not in old]
        return new

    @staticmethod
    def _checks_detail(  # noqa: PLR0911 - one return per outcome
        ctx: _Context, result: VerifyResult
    ) -> str:
        if ctx.tests_missing:
            missing = " && ".join(result.empty)
            return f"FAILED: no test ran, although there should be tests: {missing}"
        if result.skipped:
            return "skipped (no commands)"
        if result.nothing_ran:
            return "no test ran"
        if ctx.failed_before:
            return f"FAILED, and without this change too: {_failed_names(result)}"
        if ctx.changed_tests:
            return f"passed, but not with the original tests: {_names(ctx.changed_tests)}"
        if ctx.leans_on:
            return f"passed, but not without files git ignores: {_names(ctx.leans_on)}"
        if result.flaky:
            return f"passed at the second try, unstable: {_names(result.flaky)}"
        return "passed" if result.passed else f"FAILED: {_failed_names(result)}"

    async def _run_checks(self, ctx: _Context, workspace: Workspace, kind: str) -> VerifyResult:
        """Run the verification commands and note which content they are evidence for."""
        workdir, repo = workspace.path, workspace.repo
        found = await self._commands(workdir, repo)
        later = [command for command in found if command not in ctx.checks]
        ctx.later_checks += [command for command in later if command not in ctx.later_checks]
        commands = [*ctx.checks, *later]
        hidden: list[str] = []  # what the commit will not have
        # the reproduction alone: a red suite would hide whether it fails
        only = ctx.lock.files if ctx.lock is not None and kind == "expect-fail" else ()
        for _attempt in range(2):
            await self._restore_reproduction(ctx, workspace)
            if kind == "verify" and not _attempt:  # later there are files of the checks too
                hidden = [
                    path
                    for path in await unrecorded(workspace)
                    if not project.untouched(workspace, path)
                ]
            ctx.verified_tree = await workspace_tree(workspace)
            result = await self._set_up_again(ctx, workspace, ctx.verified_tree) or await verify(
                workdir,
                commands,
                timeout_s=self.settings.verify.timeout_s,
                forbidden_roots=(repo, workdir),
                only=[str(workdir / path) for path in only],
            )
            # Checks may write files (snapshots, or on purpose): what is committed then
            # differs from what was checked, so check the new content once more.
            if not result.proven or await workspace_tree(workspace) == ctx.verified_tree:
                break
        ctx.verification, ctx.verified_at = result, ctx.edits
        ctx.failed_before, ctx.inherited = False, ()  # of an earlier round
        ctx.tests_missing = kind == "verify" and (
            (result.nothing_ran and not TEST_STEPS.isdisjoint(ctx.mode.steps))
            or await self._lost_tests(ctx, workspace, result, commands)
        )
        ctx.changed_tests, ctx.leans_on, ctx.original = (), (), None
        if kind == "verify" and result.proven and not ctx.tests_missing:
            await self._check_originals(ctx, workspace, result, commands, hidden)
        if kind == "verify" and ctx.checks_failed:
            ctx.failed_before = await self._was_red_before(ctx, result)
            if ctx.failed_before and await self._lost_tests(ctx, workspace, result, commands):
                ctx.failed_before, ctx.tests_missing = False, True
            if ctx.failed_before and result.explained:
                # nor may the change have hidden a new failure: an edited test would pass
                await self._check_originals(ctx, workspace, result, commands, hidden)
        elif kind == "baseline" and result.proven and ctx.base_check is None:
            ctx.base_check = asyncio.create_task(_known(result))  # the same code, just checked
        return result

    async def _set_up_again(
        self, ctx: _Context, workspace: Workspace, tree: str
    ) -> VerifyResult | None:
        """Install again after a change of what the setup installs from. If that fails, it is
        the result of the checks: the change did it."""
        if ctx.setup_tree is None or not ctx.project.setup:
            return None
        paths = {
            *await tree_entries(workspace, tree),
            *await tree_entries(workspace, workspace.base),
        }
        manifests = [path for path in paths if project.is_manifest(path)]
        changed = await self._differs(workspace, ctx.setup_tree, tree, manifests)
        if not changed and not ctx.setup_broken:
            return None
        ctx.setup_tree = tree
        self.store.set_meta(ctx.run_id, "setup.broken", "1")  # until it is through
        self._say(ctx, "[setup] once more: the change touches what it installs from")
        failure = await self._set_up(ctx, workspace.path)
        ctx.setup_broken = failure is not None
        self.store.set_meta(ctx.run_id, "setup.broken", "1" if failure else "0")
        return failure

    async def _check_originals(
        self,
        ctx: _Context,
        workspace: Workspace,
        result: VerifyResult,
        commands: list[Check],
        hidden: list[str],
    ) -> None:
        """Whether the green checks (``result``) owe it to edited tests or to files that
        are not in the commit. Checks that are red for old reasons only are judged the same
        way: the originals may fail for these, but for no other.

        A second run in a clean worktree tells: the new code with the tests and settings
        from before the run, or the exact content to commit if none of them changed."""
        tree = ctx.verified_tree or ""
        known = await tree_entries(workspace, workspace.base)
        changes = await tree_changes(workspace, tree)
        locked = ctx.lock.files if ctx.lock else ()
        # first with the locked reproduction; if that is in an older test, also without it:
        # the step that wrote it could have weakened the other tests in the file
        protect = ctx.project.protect
        find = partial(originals.find, changes, known, ctx.checks, protect=protect)
        variants = [find(locked, result.plugins)]
        if any(path in known for path in locked):
            variants.append(find((), result.plugins))
        folders = {check.cwd for check in ctx.checks} | {""}
        for edits in variants:
            if not edits.paths:
                continue
            shown = _names(edits.paths)
            self._say(ctx, f"    tests or their settings changed ({shown}): running the originals")
            old = await mixed_tree(workspace, tree, edits.put_back)
            again = await self._verify_copy(ctx, workspace, old, ctx.checks)
            lost = await self._lost_tests(ctx, workspace, again, ctx.checks)
            if not lost and (again.proven or _as_red(again, ctx.inherited)):
                continue
            # Only a project that had no tests yet has no originals to compare with. Its first
            # tests count if the runner shows that it ran some: "exit 0" does not.
            first = (
                (again.skipped or again.nothing_ran)
                and not (
                    edits.shadows
                    or originals.shadow_modules(hidden, known, result.plugins, folders)
                )
                and result.tested
                and not any(path in known and scope.is_test(path) for path in edits.paths)
                and not await self._had_tests(ctx, workspace, commands)
            )
            if not first:
                ctx.changed_tests, ctx.original = edits.paths, again
                return
        extra = [path for path in hidden if originals.matters(path)]
        if extra:
            self._say(ctx, f"    files outside git ({_names(extra)}): checking without them")
            exact = await self._verify_copy(ctx, workspace, tree, commands)
            green = exact.proven or _as_red(exact, ctx.inherited)
            if not green or await self._lost_tests(ctx, workspace, exact, commands):
                ctx.leans_on = tuple(extra)

    async def _lost_tests(
        self,
        ctx: _Context,
        workspace: Workspace,
        result: VerifyResult,
        commands: list[Check],
    ) -> bool:
        """Whether a check that ran no test in ``result`` ran some before the change. Another
        green check must not hide that, nor one that is red for old reasons. Any other red
        result needs no such question."""
        if not (result.proven or result.nothing_ran or ctx.failed_before):
            return False
        silent = [command for command in commands if command.name in result.empty]
        return await self._had_tests(ctx, workspace, silent)

    async def _had_tests(self, ctx: _Context, workspace: Workspace, commands: list[Check]) -> bool:
        """Whether one of ``commands`` ran a test before the change, green or red. A check that
        came with the change counts only if it is pytest: that could have found tests even if
        nothing asked for it."""
        base = await self._base(ctx) if commands and ctx.base_check is not None else None
        for check in ctx.checks if base else ():
            if check.name not in ctx.ran_before:
                self._remember(
                    ctx, check.name, ran=base is not None and check.name not in base.empty
                )
        for command in commands:
            if command not in ctx.checks and not is_pytest(command.argv):
                continue
            name = command.name
            if name not in ctx.ran_before:
                found = await self._verify_copy(ctx, workspace, None, [command])
                self._remember(ctx, name, ran=not (found.nothing_ran or found.broken))
            if ctx.ran_before[name]:
                return True
        return False

    def _remember(self, ctx: _Context, command: str, *, ran: bool) -> None:
        ctx.ran_before[command] = ran
        self.store.set_meta(ctx.run_id, "checks.before", json.dumps(ctx.ran_before))

    async def _verify_copy(
        self, ctx: _Context, workspace: Workspace, tree: str | None, commands: list[Check]
    ) -> VerifyResult:
        """The checks in a clean worktree with ``tree``, or with the code from before the run."""
        async with base_copy(workspace, tree) as path:
            await asyncio.to_thread(project.bring, workspace, ctx.project.files, path)
            if ctx.project.setup and (failure := await self._set_up(ctx, path)):
                return failure
            return await verify(
                path,
                commands,
                timeout_s=self.settings.verify.timeout_s,
                forbidden_roots=(workspace.repo, workspace.path, path),
            )

    async def _was_red_before(self, ctx: _Context, result: VerifyResult) -> bool:
        """Whether the checks are red (``result``) for reasons older than the change, so that
        a repair would cost rounds and could not help. It proves nothing either.

        Documentation cannot repair any test. Otherwise every test that fails now must have
        failed before the run for the same reason: a change that alters the failure reaches
        the code under test, and then the test may well be what the task is about."""
        docs = scope.of_steps(ctx.mode.steps) == {"docs"}
        if not docs and not result.explained:
            return False
        base = await self._base(ctx)
        if base is None or base.passed or base.nothing_ran:
            return False
        if docs:
            return True
        locked = ctx.lock.files if ctx.lock else ()
        ctx.inherited = tuple(
            failure
            for failure in result.failures
            if any(map(failure.same_as, base.failures)) and failure.file not in locked
            if not failure.asked_for(ctx.task)
        )
        return len(ctx.inherited) == len(result.failures)

    async def _review(  # noqa: PLR0911, PLR0912 - one return per outcome
        self, ctx: _Context, report: RunReport
    ) -> tuple[bool, str]:
        policy = self.settings.verify.critic
        # a review of an earlier version of the code does not prove this one
        earlier, ctx.review, ctx.reviewed_at = ctx.review, None, ctx.edits
        failed = ctx.checks_failed or ctx.failed_before or bool(ctx.changed_tests)
        if (
            "critic" not in ctx.roles
            or policy == "never"
            or (policy == "on-failure" and not failed)
        ):
            if ctx.blocked and earlier is not None:
                report.notes.append(
                    "the critic objected to an earlier version, and by policy nobody asked it "
                    "about the repair: "
                    + "; ".join(guard.visible(item.finding.title) for item in earlier.findings[:5])
                )
            return True, "skipped by policy"
        if ctx.workspace is None:
            return True, "skipped (nothing written)"
        if policy == "always" and ctx.checks_failed:
            # A repair comes first, or the run fails: either way nobody needs an opinion on
            # this version. What the critic found in an earlier one still has to be fixed.
            ctx.review, ctx.reviewed_tree = earlier, None
            return True, "waits for green checks"
        critic = ctx.roles["critic"]
        try:
            diff = await workspace_diff(ctx.workspace, whole=True)
            if not diff:
                return False, "the worker changed nothing"
            ctx.reviewed_tree = await workspace_tree(ctx.workspace)
            if risks := await self._may_not_show(ctx, ctx.workspace, report, diff, critic):
                report.risks = risks
                self._hold(ctx, report, "not reviewed: nobody agreed to show this to a critic")
                return False, "stopped before the review: possible secrets in the change"
            ctx.review = await self._ask_critic(ctx, diff, critic)
        except DiffTooLargeError as exc:
            if not await self._unreviewed(ctx, ctx.workspace, report, str(exc)):
                return False, "stopped: the change is too large to review"
            return self._unanswered(ctx, earlier)
        spare = None
        if not _answered(ctx.review):
            spare = await self._spare_critic(ctx, report, critic)
        if spare and await self._may_not_show(ctx, ctx.workspace, report, diff, spare):
            report.notes.append(f"critic {critic} failed; you did not agree to show it to {spare}")
            spare = None
        if spare:
            self._say(ctx, f"    critic {critic} failed — asking {spare}")
            with self._busy({"critic": spare}):
                second = await self._ask_critic(ctx, diff, spare)
            if _answered(second):
                ctx.review = second
                ctx.roles["critic"] = spare
                self.store.set_meta(ctx.run_id, "role.critic", str(spare))
                report.roles["critic"] = str(spare)
                report.notes.append(f"critic {critic} failed; {spare} reviewed instead")
            else:
                report.notes.append(f"critics {critic} and {spare} both failed")
        if not _answered(ctx.review):
            return self._unanswered(ctx, earlier)
        ctx.blocked = ctx.review.blocks_at(self.settings.verify.fail_on)
        self.store.set_meta(ctx.run_id, "review.blocked", "1" if ctx.blocked else "0")
        return True, f"{len(ctx.review.findings)} finding(s)"

    async def _may_not_show(
        self, ctx: _Context, workspace: Workspace, report: RunReport, diff: str, critic: RoleSpec
    ) -> list[str]:
        """The new secrets that keep ``diff`` from ``critic``; empty: it may see the diff.

        A critic is another vendor, so a person must say yes. The yes covers exactly this
        content and this critic: one that replaces a failed critic is asked about too."""
        tree = ctx.reviewed_tree or ""
        head, _ = await head_commit(workspace)
        checked = await self._guard(ctx, workspace, tree, head)
        found = [item for item in checked if item.rule == "secret"]
        # the guard does not read very large files, but their changed lines are in the diff
        found = found or await asyncio.to_thread(guard.diff_secrets, diff)
        if not found or (tree, str(critic)) in ctx.shown:
            return []
        risks = [str(item) for item in found]
        question = "\n  - ".join(["This change contains:", *risks])
        question += f"\nShow it to the critic ({critic}) anyway? The commit is asked separately."
        if not await self._confirmed(ctx, "risky", workspace.branch, question):
            return risks
        ctx.shown.add((tree, str(critic)))
        report.notes += [f"shown to {critic} with your yes: {risk}" for risk in risks]
        return []

    async def _unreviewed(
        self, ctx: _Context, workspace: Workspace, report: RunReport, why: str
    ) -> bool:
        """Whether to go on with a change that no critic can read. Its size is the worker's
        doing, so it must not switch the review off: a person decides."""
        report.notes.append(f"not reviewed: {why}")
        if ctx.checks_failed:
            return True  # a repair or a failure comes next, not the commit
        question = f"No critic can review this change: {why}.\nGo on without a review?"
        if await self._confirmed(ctx, "risky", workspace.branch, question):
            return True
        report.risks = ["the change is too large to review"]
        self._hold(ctx, report, "not committed: nobody agreed to go on without a review")
        return False

    def _hold(self, ctx: _Context, report: RunReport, why: str) -> None:
        """Stop for want of a person's yes to ``report.risks``."""
        report.held = True
        for risk in report.risks:  # a batch or a race shows no notes of its runs
            self._say(ctx, f"[guard] needs your yes: {risk}")
        report.notes += [f"needs your yes: {risk}" for risk in report.risks]
        report.notes.append(
            f"{why}; the changes stay in the worktree, and "
            f"'orchestra run --resume {ctx.run_id}' asks again"
        )

    @staticmethod
    def _unanswered(ctx: _Context, earlier: ReviewReport | None) -> tuple[bool, str]:
        """No critic answered. Objections nobody could check again stay open."""
        if not ctx.blocked:
            return True, "no critic answered: this change is not reviewed"
        ctx.review, ctx.reviewed_tree = earlier, None
        if ctx.checks_failed:
            return True, "no critic answered; the earlier findings stay open"
        return False, (
            "a critic found blocking problems and no critic could check the repair; "
            "--resume asks again"
        )

    async def _ask_critic(self, ctx: _Context, diff: str, critic: RoleSpec) -> ReviewReport:
        assert ctx.workspace is not None  # noqa: S101 - _review checked it
        worker = ctx.roles.get("worker")
        spec = ctx.task + (f"\n\nPlan:\n{ctx.plan.model_dump_json(indent=2)}" if ctx.plan else "")
        log = ctx.verification.log if ctx.verification else None
        concerns = []
        if ctx.changed_tests and ctx.original is not None:
            edited = data_block("EDITED-TESTS", "\n".join(ctx.changed_tests))
            originals_log = data_block("ORIGINAL-TEST-LOG", ctx.original.log)
            concerns += [JUDGE_EDITS, edited, originals_log]
        if ctx.failed_before and ctx.verification is not None and ctx.verification.failures:
            old = data_block("OLD-FAILURES", describe(ctx.verification.failures))
            concerns += [JUDGE_OLD_FAILURES, old]
        return await run_review(
            self.providers,
            diff,
            ctx.workspace.path,
            [critic],
            spec=spec,
            test_log=log,
            concern="\n\n".join(concerns) or None,
            author_vendor=worker.vendor if worker else None,
            record=service.make_recorder(self.store, ctx.run_id),
        )

    async def _spare_critic(
        self, ctx: _Context, report: RunReport, failed: RoleSpec
    ) -> RoleSpec | None:
        """Another critic for one that gave no answer, once per run: never the author's
        vendor, never the failed critic's pool, and another vendor before another pool."""
        if ctx.review and any(x.result.error in SPENT_ERRORS for x in ctx.review.outcomes):
            ctx.down.add(_pool(failed))
        if ctx.critic_replaced:
            return None
        ctx.critic_replaced = True
        self.store.set_meta(ctx.run_id, "critic.replaced", str(failed))
        worker = ctx.roles.get("worker")
        # A fresh router: the failure may have been this pool's limit.
        router = await autoroute.make_router(
            self.settings, self.providers, self.store, self.strategy, load=self.load
        )
        spare = _other_agent(router, "critic", failed, avoid={worker.vendor} if worker else set())
        if spare is None:
            report.notes.append(f"critic {failed} failed and no other critic is available")
        return spare

    def _needs_repair(self, ctx: _Context) -> str:
        problems = []
        if ctx.verification is not None and ctx.checks_failed:
            if ctx.tests_missing:
                problems.append(TESTS_MISSING)
            if ctx.must_keep_tests and ctx.original is not None:
                problems.append(ORIGINALS_FAIL)
                problems.append(data_block("EDITED-TESTS", "\n".join(ctx.changed_tests)))
                problems.append(_what_failed(ctx.original))
            else:
                problems.append(_what_failed(ctx.verification, ctx.inherited))
        if ctx.review is not None and ctx.review.blocks_at(self.settings.verify.fail_on):
            findings = [item.finding.model_dump() for item in ctx.review.findings]
            problems.append(
                data_block("FINDINGS", json.dumps(findings, indent=2, ensure_ascii=False))
            )
        return "\n\n".join(problems)

    async def _repair_loop(self, ctx: _Context, report: RunReport) -> bool:
        max_fixes = self.settings.verify.max_fixes
        # in a mode that only writes tests or documentation, the repair does so too
        kinds = [step for step in ("implement", "tests", "docs") if step in ctx.mode.steps]
        kind = kinds[0] if kinds else "implement"
        while problems := self._needs_repair(ctx):
            limit = max_fixes + (ctx.handoff_at or 0)
            if ctx.fixes >= limit:
                report.notes.append(f"still failing after {ctx.fixes} repair round(s)")
                if not await self._handoff(ctx, report):
                    return False
                continue
            ctx.fixes += 1
            self._say(ctx, f"[repair {ctx.fixes}/{limit}] …")
            note = ""
            if self.decider.takes_notes:
                prompt = RepairPrompt(ctx.run_id, ctx.fixes, limit)
                note = (await self.decider.repair_note(prompt)).strip()
            if note:
                self.store.set_meta(ctx.run_id, f"repair.note.{ctx.fixes}", note)
                # the person's own words: plain text after the untrusted DATA blocks
                problems += f"\n\nNote from the user for this round:\n{note}"
            ok, detail = await self._work(kind, ctx, findings=problems)
            # saved once the round ran: a cancel or crash inside it does not use it up
            self.store.set_meta(ctx.run_id, "fixes", str(ctx.fixes))
            report.steps.append(StepLog(f"repair-{ctx.fixes}", "done" if ok else "failed", detail))
            if not ok:
                report.notes.append(f"repair round {ctx.fixes} failed: {detail[:200]}")
                if not await self._handoff(ctx, report):
                    return False
                continue  # the new worker repairs first; nothing changed to check yet
            await self._verify_step("verify", ctx)
            if "review" in ctx.mode.steps:
                ok, detail = await self._review(ctx, report)
                if not ok:
                    report.notes.append(detail)
                    return False
        return True

    async def _handoff(self, ctx: _Context, report: RunReport) -> bool:
        """Give the stuck worker's task to a worker of another vendor, once per run."""
        stuck = ctx.roles.get("worker")
        if not ctx.handoff or ctx.handoff_at is not None or stuck is None:
            return False
        if self.settings.verify.max_fixes == 0:
            return False  # no repair rounds wanted, so none for a second worker either
        # A fresh router: the stuck worker's rounds may have moved the pools.
        router = await autoroute.make_router(
            self.settings, self.providers, self.store, self.strategy, load=self.load
        )
        fresh = self._next_worker(ctx, router, stuck, stuck=True)
        if fresh is None:
            return False
        ctx.handoff_at = ctx.fixes
        ctx.handoff_note = self._stuck_summary(ctx, report, stuck)
        self._assign(ctx, "worker", fresh)
        for key, value in (
            ("handoff.from", str(stuck)),
            ("handoff.at", str(ctx.fixes)),
            ("handoff.note", ctx.handoff_note),
        ):
            self.store.set_meta(ctx.run_id, key, value)
        report.roles["stuck-worker"] = str(stuck)
        report.notes.append(f"worker {stuck} was stuck; {fresh} took over")
        self._say(ctx, f"[handoff] {stuck} is stuck → {fresh} takes over")
        return True

    @staticmethod
    def _stuck_summary(ctx: _Context, report: RunReport, stuck: RoleSpec) -> str:
        lines = [f"Agent {stuck} made {ctx.fixes} repair round(s) and the task still fails."]
        lines += [
            f"{step.kind}: {step.status} — {step.detail[:300]}"
            for step in report.steps
            if step.kind == "implement" or step.kind.startswith("repair-")
        ]
        return "\n".join(lines)

    async def _guarded(
        self, ctx: _Context, workspace: Workspace, report: RunReport
    ) -> tuple[str, str] | None:
        """The tree to commit and the commit to put it on, once nothing needs a person's yes
        or a person gave it; ``None`` stops the run before the commit. A yes covers exactly
        what was shown: if the files, the branch or the findings changed while the question
        was open, the new state is checked again."""
        agreed = None
        while True:
            tree = await workspace_tree(workspace)
            head, _ = await head_commit(workspace)
            found = await self._guard(ctx, workspace, tree, head)
            report.risks = [str(item) for item in found if item.blocks]
            state = (tree, head, tuple(report.risks))
            if not report.risks or state == agreed:
                break
            question = "\n  - ".join(
                ["This change contains things that only you can accept:", *report.risks]
            )
            question += f"\nCommit it to branch {workspace.branch} anyway?"
            if not await self._confirmed(ctx, "risky", workspace.branch, question):
                self._hold(ctx, report, "not committed: nobody accepted the risky changes")
                return None
            agreed = state
        if report.risks:
            report.notes += [f"accepted by you: {risk}" for risk in report.risks]
            self.store.set_meta(ctx.run_id, "guard.accepted", "\n".join(report.risks))
        outside = [guard.visible(item.path) for item in found if item.rule == "outside-plan"]
        if outside:
            more = f" and {len(outside) - 5} more" if len(outside) > 5 else ""
            report.notes.append(f"files outside the plan: {', '.join(outside[:5])}{more}")
        report.notes += [
            f"look at it: {item}"
            for item in found
            if not item.blocks and item.rule != "outside-plan"
        ]
        return tree, head

    async def _guard(
        self, ctx: _Context, workspace: Workspace, tree: str, head: str
    ) -> list[guard.Finding]:
        changes = await tree_changes(workspace, tree)
        folders = await hook_dirs(workspace.repo)
        # large files take seconds: a thread keeps the window and the cancel watcher going
        found = await asyncio.to_thread(
            guard.check,
            changes,
            plan=ctx.plan,
            hook_dirs=folders,
            allowed=scope.of_steps(ctx.mode.steps),
        )
        if ctx.lock is not None:
            loose = await self._differs(workspace, ctx.lock.tree, tree, ctx.lock.loose)
            found = [guard.Finding("unlocked-test", path) for path in loose] + found
        own = self.store.meta(ctx.run_id).get("commit")
        if head != workspace.base and not (own and head.startswith(own)):
            # their content may differ from the result: a secret added and removed again
            found.insert(0, guard.Finding("foreign-commit", workspace.branch))
        return found

    async def _commit(self, ctx: _Context, report: RunReport) -> bool:
        assert ctx.workspace is not None  # noqa: S101 - only called for writing modes
        branch = ctx.workspace.branch
        if not await self._confirmed(
            ctx, "commit", branch, f"Commit the result to branch {branch}?"
        ):
            report.notes.append("commit not confirmed; changes left in the worktree")
            return False
        worker = ctx.roles.get("worker")
        meta = self.store.meta(ctx.run_id)
        earlier = meta.get("worker.before") or meta.get("handoff.from")
        took_over = f" (took over from {earlier})" if earlier else ""
        # after the questions: a person may have edited the worktree while one was open
        agreed = await self._guarded(ctx, ctx.workspace, report)
        if agreed is None:
            return False
        tree, head = agreed
        ctx.committed_tree = tree
        proof = ctx.proof(tree)
        if ctx.failed_before and ctx.verification is not None:
            report.notes.append(
                "the checks fail without this change too, so they prove nothing: "
                + _failed_names(ctx.verification)
            )
        if ctx.verification is not None and ctx.verification.flaky:
            report.notes.append(
                "unstable, failed once and then passed: " + _names(ctx.verification.flaky)
            )
        if proof == "tests-changed":
            compared = ctx.original is not None and not (
                ctx.original.skipped or ctx.original.nothing_ran
            )
            why = (
                "the original tests do not pass with this code, only the changed ones do"
                if compared
                else "no test from before this run backs the result, only checks it set up itself"
            )
            report.notes.append(f"{why}; check every edit of {_names(ctx.changed_tests)}")
        elif ctx.changed_tests:
            report.notes.append(
                "the original tests fail for new reasons, which the edited ones do not show; "
                f"check every edit of {_names(ctx.changed_tests)}"
            )
        if ctx.leans_on:
            report.notes.append(
                "the checks pass only with files that are not in the commit, so they do not "
                f"count: {_names(ctx.leans_on)}"
            )
        elif ctx.verification is not None and ctx.verification.proven and "tests" not in proof:
            report.notes.append("the code changed after the checks passed: they do not count")
        if "review" in proof and ctx.review is not None and ctx.review.unseen:
            unseen = _names(ctx.review.unseen)
            report.notes.append(f"the critic saw only the numbers of long lock files: {unseen}")
        critic = f"critic {ctx.roles.get('critic')}" if "review" in proof else "not reviewed"
        message = (
            f"orchestra {report.mode}: {ctx.task.strip().splitlines()[0][:72]}\n\n"
            f"Run {ctx.run_id}; worker {worker}{took_over}; {critic}.\n"
            f"Proof: {proof}."
        )
        sha = await commit(ctx.workspace, message, tree=tree, parent=head)
        report.commit = sha
        if sha is None:
            report.notes.append("nothing to commit")
        else:
            self.store.set_meta(ctx.run_id, "commit", sha)
            commit_id, committed = await head_commit(ctx.workspace)
            if committed != tree:  # defence in depth: hooks are off, nothing should differ
                proof = "none"
                report.notes.append("the commit differs from the checked code: proof dropped")
            self.store.set_meta(ctx.run_id, "proof.commit", commit_id)
        report.proof = proof
        self.store.set_meta(ctx.run_id, "proof", proof)
        self._say(ctx, f"[proof] {proof}")
        return True
