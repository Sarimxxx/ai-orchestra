"""Run one (task, arm) pair in a throwaway repository and judge it with hidden tests.

Every pair starts from the same commit of the task's files. The orchestrator works in a
worktree of that repository (as ``orchestra run`` does); a solo agent works in the
repository itself. Afterwards the controller measures the patch, adds the hidden tests and
runs them with its own interpreter, ignoring any pytest configuration or conftest the agent
may have written. Quota is read before and after each pair (zero-cost reads).
"""

from __future__ import annotations

import json
import re
import secrets
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from orchestra import autoroute, service
from orchestra.bench.arms import Arm
from orchestra.bench.tasks import BenchTask, write_tree
from orchestra.core.config import Settings
from orchestra.core.errors import NoAgentError, OrchestraError
from orchestra.core.models import Proof, ProviderName
from orchestra.core.scratch import new_agent_dir, rmtree
from orchestra.core.state import StateStore
from orchestra.modes.run import NUDGE, STEP_PROMPTS, WORKER_RULES, RunEngine, RunReport
from orchestra.prompts import compose
from orchestra.providers import Provider, TaskRequest
from orchestra.race import run_race
from orchestra.routing.router import pool_of
from orchestra.workspace import JUNK_PATHSPECS, git, verify

HIDDEN_DIR = "_bench_hidden"
#: Raised when a prompt or a rule of counting changes: rows of another protocol are neither
#: resumed nor compared with new ones. 1: before claims were recorded; 2: ADR 0016.
PROTOCOL = 2
Status = Literal["solved", "failed", "error"]
Emit = Callable[[str], None]
#: A run that failed for these reasons says nothing about ability: retry after the reset.
_RETRY_OUTCOMES = frozenset({"quota", "auth"})
#: Tells every arm the same thing about how it is judged.
JUDGED_NOTE = "The result is judged by tests you cannot see; you may write and run your own."
#: Solo arms only: a plain way to say "not done". The orchestrator says it with its proof level.
CLAIM_NOTE = (
    "End your final message with one line of its own: 'RESULT: done' if the task is completely "
    "solved, or 'RESULT: not done' and the reason if any part of it is not."
)
_CLAIM = re.compile(r"^[^\w\n]*RESULT[^\w\n]*:[^\w\n]*(.*)$", re.IGNORECASE | re.MULTILINE)
#: Levels that ``orchestra merge`` takes without a second yes (ADR 0015).
_PROVEN: frozenset[Proof] = frozenset({"tests+review", "tests", "review"})


def solo_claims(ok: bool, text: str) -> bool:
    """Whether a solo agent says the task is done (ADR 0016). The last answer counts. Without
    the line an agent that ended normally claims it: that is how a person reads "I fixed it"."""
    said = _CLAIM.findall(text)
    return ok and (not said or re.match(r"done(?![\w-])", said[-1], re.IGNORECASE) is not None)


def run_claims(report: RunReport | None) -> bool:
    """Whether the orchestrator calls its result proven (ADR 0016)."""
    return report is not None and report.status == "done" and report.proof in _PROVEN


def solo_prompt(task: BenchTask) -> str:
    """The orchestrator's own implementer prompt, minus what only the orchestrator adds
    (plan, verification loop, critic, repairs): the comparison measures those, not
    wording."""
    return compose(
        "You are the implementer. Implement the task completely, with tests for new behaviour.",
        WORKER_RULES,
        STEP_PROMPTS["implement"],
        f"Task:\n{task.prompt}",
        JUDGED_NOTE,
        CLAIM_NOTE,
    )


class PairResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    #: See :data:`PROTOCOL`; rows from before the field existed are protocol 1.
    protocol: int = Field(default=1, ge=1)
    scenario: str
    arm: str
    task: str
    #: Repeat number (``--k``); results written before repeats existed are repeat 0.
    rep: int = Field(default=0, ge=0)
    status: Status
    solved: bool
    #: The arm said the task is done; with ``solved`` false that is a false "done".
    #: ``None``: written before this was recorded (ADR 0016).
    claimed: bool | None = None
    #: What the orchestrator says backs its result (ADR 0015).
    proof: Proof | None = None
    duration_s: float = Field(ge=0.0)
    patch_lines: int = Field(ge=0)
    #: ``provider/pool`` -> used fraction of the 5-hour window spent by this pair.
    quota: dict[str, float] = Field(default_factory=dict)
    error: str | None = None
    #: Tail of the hidden-test log.
    detail: str = ""
    #: Tail of the agent's final message (solo arms), for diagnosing odd results.
    agent_text: str = ""
    finished_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


async def _git_ok(cwd: Path, *args: str) -> str:
    result = await git(cwd, *args)
    if not result.ok:
        raise OrchestraError(f"git {' '.join(args)} failed: {result.stderr_text.strip()}")
    return result.stdout_text.strip()


async def init_repo(path: Path, files: Mapping[str, bytes]) -> str:
    """A fresh repository holding ``files`` in one commit; returns that commit."""
    path.mkdir(parents=True)
    write_tree(files, path)
    await _git_ok(path, "init", "--quiet", "--initial-branch=main")
    for key, value in (
        ("user.name", "ai-orchestra bench"),
        ("user.email", "bench@localhost"),
        ("commit.gpgsign", "false"),
        ("core.autocrlf", "false"),
    ):
        await _git_ok(path, "config", key, value)
    await _git_ok(path, "add", "-A")
    await _git_ok(path, "commit", "--quiet", "-m", "task")
    return await _git_ok(path, "rev-parse", "HEAD")


async def _tree_state(path: Path) -> str:
    """Staged diff against HEAD: equal before and after means nothing was changed."""
    await _git_ok(path, "add", "-A", "--", ".", *JUNK_PATHSPECS)
    return await _git_ok(path, "diff", "--cached", "--no-color", "--no-ext-diff", "HEAD")


async def patch_lines(path: Path, base: str) -> int:
    """Lines added plus deleted since ``base`` (committed or not), build junk excluded."""
    await _git_ok(path, "add", "-A", "--", ".", *JUNK_PATHSPECS)
    numstat = await _git_ok(path, "diff", "--cached", "--numstat", base)
    total = 0
    for line in numstat.splitlines():
        added, deleted, _name = line.split("\t", 2)
        total += (int(added) if added.isdigit() else 0) + (int(deleted) if deleted.isdigit() else 0)
    return total


#: Imports the real pytest before any of the agent's files are importable, then puts the
#: work *behind* the standard library and site-packages: a planted ``pytest.py``,
#: ``_pytest/`` or stdlib-named module cannot replace the judge. What pytest counted goes to a
#: file at the very end: work that exits early, with whatever code, leaves none. The file has a
#: random name that is in no global and no list of arguments. The tests and the work still share a
#: process, so code written to attack exactly this could find it (as in ``pytest_run.py``).
_JUDGE = """
import json
import sys
import pytest

class Count:
    passed = failed = 0
    def pytest_collectreport(self, report):
        self.failed += report.failed
    def pytest_runtest_logreport(self, report):
        self.failed += report.failed
        self.passed += report.passed and report.when == "call"

def judge():
    work, out, *options = sys.argv[1:]
    del sys.argv[1:], sys.orig_argv[1:]
    sys.path.extend([work + "/src", work])
    count = Count()
    code = int(pytest.main(options, plugins=[count]))
    with open(out, "w", encoding="utf-8") as file:
        json.dump([code, count.passed, count.failed], file)
    return code

sys.exit(judge())
"""


def _all_passed(counted: Path) -> bool:
    """Whether the judge came to its end, ran tests and saw none fail."""
    try:
        code, passed, failed = json.loads(counted.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(code == 0 and passed > 0 and failed == 0)


async def judge(task: BenchTask, path: Path, *, timeout_s: float = 300.0) -> tuple[bool, str]:
    """Run the hidden tests against the code in ``path``.

    The tests live in a controller-owned temp folder (never inside the agent's tree, which
    may contain links), run under ``python -I`` (no cwd, no PYTHONPATH, no user site) with
    an empty pytest config and no conftest files.
    """
    with tempfile.TemporaryDirectory(prefix="orchestra-judge-") as tmp:
        hidden = Path(tmp) / HIDDEN_DIR
        write_tree(task.hidden, hidden)
        counted = Path(tmp) / f"{secrets.token_hex(16)}.json"
        ini = Path(tmp) / "pytest.ini"
        ini.write_text("[pytest]\n", encoding="utf-8")
        command = [
            sys.executable,
            "-I",  # ignores PYTHON* variables, so the bytecode cache is set here instead
            "-X",
            f"pycache_prefix={Path(tmp) / 'pyc'}",
            "-c",
            _JUDGE,
            str(path),
            str(counted),
            "-q",
            "-p",
            "no:cacheprovider",
            "--noconftest",
            "-c",
            str(ini),
            "--rootdir",
            tmp,
            str(hidden),
        ]
        result = await verify(path, [command], timeout_s=timeout_s)
        solved = result.passed and _all_passed(counted)
    log = result.log[-4000:]
    if result.passed and not solved:
        log += "\n[the hidden tests did not run to their end]"
    return solved, log


def _five_hour(views: list[service.QuotaView]) -> dict[str, float]:
    used: dict[str, float] = {}
    for view in views:
        if view.snapshot is None:
            continue
        for window in view.snapshot.windows:
            if window.kind == "5h" and window.used_fraction is not None:
                used[f"{view.provider}/{view.snapshot.pool}"] = window.used_fraction
    return used


def quota_delta(before: Mapping[str, float], after: Mapping[str, float]) -> dict[str, float]:
    """Spent share per pool; a drop beyond noise means the window rolled over: unknown."""
    spent = {}
    for pool, start in before.items():
        end = after.get(pool)
        if end is None or end < start - 0.005:
            continue
        spent[pool] = round(max(0.0, end - start), 6)
    return spent


def _why_failed(report: RunReport) -> str:
    failed = next((step for step in report.steps if step.status == "failed"), None)
    return f"{failed.kind}: {failed.detail[:500]}" if failed else "run failed"


@dataclass(frozen=True, slots=True)
class _Work:
    """What an arm left behind, before the hidden tests see it."""

    path: Path
    error: str | None = None
    #: Says nothing about the arm: a limit or a login ended it, or a race was short of a racer.
    #: Decided before the hidden tests run, and repeated whatever they say; a repeat that
    #: depended on the verdict would favour the arm.
    void: bool = False
    claimed: bool = False
    proof: Proof | None = None
    text: str = ""


class BenchRunner:
    def __init__(
        self,
        settings: Settings,
        providers: Mapping[ProviderName, Provider],
        store: StateStore,
        *,
        scenario: str,
        emit: Emit = lambda _line: None,
        work_root: Path | None = None,
    ) -> None:
        self.work_root = work_root or settings.resolved_state_dir() / "bench" / "work"
        self.settings = settings
        self.providers = providers
        self.store = store
        self.scenario = scenario
        self.emit = emit

    async def _quota(self) -> dict[str, float]:
        """A reading of now: within one command, quota is otherwise read every 15 minutes."""
        with service.command_quota("bench"):
            return _five_hour(await service.collect_quota(self.providers, self.store))

    async def run_pair(self, task: BenchTask, arm: Arm, rep: int = 0) -> PairResult:
        root = new_agent_dir(self.work_root, "pair-")  # see core/scratch.py
        try:
            # Each pair is a command of its own: its router must not see the quota of the last one.
            with service.command_quota("bench"):
                result = await self._run_pair(task, arm, root)
        finally:
            rmtree(root)
        return result.model_copy(update={"rep": rep}) if rep else result

    async def _run_pair(self, task: BenchTask, arm: Arm, root: Path) -> PairResult:
        repo = root / "repo"
        base = await init_repo(repo, task.files)
        before = await self._quota()
        started = time.monotonic()
        try:
            if arm.racers:
                work = await self._race(task, repo, root / "state", arm)
            elif arm.is_orchestra:
                work = await self._orchestra(task, repo, root / "state", arm)
            else:
                work = await self._solo(task, arm, repo)
        except NoAgentError as exc:
            if not exc.parked:
                raise
            work = _Work(repo, error=f"quota: {exc}", void=True)
        duration = time.monotonic() - started
        spent = quota_delta(before, await self._quota())
        lines = await patch_lines(work.path, base)
        solved, log = await judge(task, work.path)
        status: Status = "error" if work.void else "solved" if solved else "failed"
        return PairResult(
            protocol=PROTOCOL,
            scenario=self.scenario,
            arm=arm.name,
            task=task.id,
            status=status,
            solved=solved,
            claimed=work.claimed,
            proof=work.proof,
            duration_s=round(duration, 2),
            patch_lines=lines,
            quota=spent,
            error=work.error,
            detail=log,
            agent_text=work.text[-1500:],
        )

    def _engine(self, state: Path, arm: Arm) -> RunEngine:
        # Worktrees go to the pair's own temp folder; history and quota use the real store.
        update: dict[str, object] = {"state_dir": state}
        if arm.worker is not None:
            update["roles"] = self.settings.roles.model_copy(update={"worker": str(arm.worker)})
        if not arm.critic:
            update["verify"] = self.settings.verify.model_copy(update={"critic": "never"})
        settings = self.settings.model_copy(update=update)
        return RunEngine(settings, self.providers, self.store, emit=self.emit)

    def _hit_limit(self, *run_ids: int | None) -> bool:
        """Whether an agent of these runs stopped at a limit or a login."""
        return any(
            attempt.outcome in _RETRY_OUTCOMES
            for run_id in run_ids
            if run_id
            for attempt in self.store.attempts(run_id)
        )

    async def _orchestra(self, task: BenchTask, repo: Path, state: Path, arm: Arm) -> _Work:
        # A pinned worker keeps the task: a handoff would measure another agent under its name.
        handoff = None if arm.worker is None else False
        report = await self._engine(state, arm).run(task.mode, task.prompt, repo, handoff=handoff)
        done = report.status == "done"
        # A limit that another agent made up for did not end the run; the last attempt did.
        last = self.store.attempts(report.run_id)[-1:] if report.run_id else []
        return _Work(
            Path(report.worktree) if report.worktree else repo,
            error=None if done else _why_failed(report),
            void=not done and any(one.outcome in _RETRY_OUTCOMES for one in last),
            claimed=run_claims(report),
            proof=report.proof,
        )

    async def _race(self, task: BenchTask, repo: Path, state: Path, arm: Arm) -> _Work:
        race = await run_race(
            self._engine(state, arm), task.mode, task.prompt, repo, arm.racers, emit=self.emit
        )
        runs = [entry.report for entry in race.entries if entry.report is not None]
        # A race whose shared plan failed has no entries, but all its racers were there: that is
        # a failure of the arm, as it is for a single run.
        started = self.store.meta(race.race_id or 0).get("racers", "").split(",")
        short = (
            len(started) < len(arm.racers)
            or len(runs) < len(race.entries)
            or self._hit_limit(race.race_id, *(run.run_id for run in runs))
        )
        won = race.entries[race.winner].report if race.winner is not None else None
        if won is None or won.worktree is None:
            failures = [_why_failed(run) for run in runs if run.status != "done"]
            failures += [entry.error for entry in race.entries if entry.error]
            error = "; ".join([race.reason or "no winner", *race.notes, *failures])
            return _Work(repo, error=error[:1000], void=short)
        return _Work(
            Path(won.worktree),
            error="; ".join(["a racer is missing, or an agent hit a limit", *race.notes])[:1000]
            if short
            else None,
            void=short,
            claimed=run_claims(won),
            proof=won.proof,
        )

    async def _solo(self, task: BenchTask, arm: Arm, repo: Path) -> _Work:
        role = arm.role
        if role is None:
            raise OrchestraError("a solo arm needs a role")
        provider = self.providers.get(role.provider)
        if provider is None:
            return _Work(repo, error=f"provider {role.provider} is not enabled", void=True)
        # A solo arm calls its CLI directly, so it must honour what the router enforces for
        # the orchestrator: a blocked pool (Claude's reserve included) is parked, not spent.
        pools = await autoroute.pool_views(self.settings, self.providers, self.store)
        view = pools.get((role.provider, pool_of(role)))
        if view is not None and view.state == "blocked":
            blocked = f"quota: {role.provider} pool blocked ({view.reason})"
            return _Work(repo, error=blocked, void=True)
        request = TaskRequest(
            prompt=solo_prompt(task),
            cwd=repo,
            model=role.model,
            effort=role.effort,
            access="workspace-write",
        )
        run_id = self.store.start_run("bench:solo")
        record = service.make_recorder(self.store, run_id)
        before = await _tree_state(repo)
        result = await provider.run(request)
        record("worker", provider, request, result)
        if result.ok and await _tree_state(repo) == before:
            # The same single nudge the orchestrator's worker gets (modes/run.py).
            request = replace(request, prompt=compose(request.prompt, NUDGE))
            self.emit("    solo agent changed nothing — asking once more")
            result = await provider.run(request)
            record("worker", provider, request, result)
        self.store.finish_run(run_id, "done" if result.ok else "failed")
        return _Work(
            repo,
            error=None if result.ok else f"{result.error}: {result.error_message}",
            void=result.error in _RETRY_OUTCOMES,
            claimed=solo_claims(result.ok, result.text),
            text=result.text,
        )
