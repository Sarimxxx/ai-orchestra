"""Run one (task, arm) pair in a throwaway repository and judge it with hidden tests.

Every pair starts from the same commit of the task's files. The orchestrator works in a
worktree of that repository (as ``orchestra run`` does); a solo agent works in the
repository itself. Afterwards the controller measures the patch, adds the hidden tests and
runs them with its own interpreter, ignoring any pytest configuration or conftest the agent
may have written. Quota is read before and after each pair (zero-cost reads).
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from orchestra import service
from orchestra.bench.arms import Arm
from orchestra.bench.tasks import BenchTask, write_tree
from orchestra.core.config import Settings
from orchestra.core.errors import OrchestraError
from orchestra.core.models import ProviderName
from orchestra.core.state import StateStore
from orchestra.modes.run import NUDGE, STEP_PROMPTS, WORKER_RULES, RunEngine
from orchestra.prompts import compose
from orchestra.providers import Provider, TaskRequest
from orchestra.workspace import JUNK_PATHSPECS, git, verify

HIDDEN_DIR = "_bench_hidden"
Status = Literal["solved", "failed", "error"]
Emit = Callable[[str], None]
#: A run that failed for these reasons says nothing about ability: retry after the reset.
_RETRY_OUTCOMES = frozenset({"quota", "auth"})
#: Tells every arm the same thing about how it is judged.
JUDGED_NOTE = "The result is judged by tests you cannot see; you may write and run your own."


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
    )


class PairResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scenario: str
    arm: str
    task: str
    status: Status
    solved: bool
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


#: ``os.path.isjunction`` exists from Python 3.12; before that rmtree is the only guard.
_isjunction: Callable[[str], bool] = getattr(os.path, "isjunction", lambda _path: False)


def _force_remove(function: Callable[..., Any], path: str, _exc: object) -> None:
    # git marks its objects read-only on Windows; never change rights through a link.
    if not (Path(path).is_symlink() or _isjunction(path)):
        os.chmod(path, stat.S_IWRITE)  # noqa: PTH101 - str path from shutil
    function(path)


def rmtree(path: Path) -> None:
    if not path.exists():
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_force_remove)
    else:  # pragma: no cover - Python 3.11
        shutil.rmtree(path, onerror=_force_remove)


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
#: ``_pytest/`` or stdlib-named module cannot replace the judge.
_JUDGE = """
import sys
import pytest
work = sys.argv[1]
sys.path += [work + "/src", work]
sys.exit(pytest.main(sys.argv[2:]))
"""


async def judge(task: BenchTask, path: Path, *, timeout_s: float = 300.0) -> tuple[bool, str]:
    """Run the hidden tests against the code in ``path``.

    The tests live in a controller-owned temp folder (never inside the agent's tree, which
    may contain links), run under ``python -I`` (no cwd, no PYTHONPATH, no user site) with
    an empty pytest config and no conftest files.
    """
    with tempfile.TemporaryDirectory(prefix="orchestra-judge-") as tmp:
        hidden = Path(tmp) / HIDDEN_DIR
        write_tree(task.hidden, hidden)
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
    return result.passed, result.log[-4000:]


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
        return _five_hour(await service.collect_quota(self.providers, self.store))

    async def run_pair(self, task: BenchTask, arm: Arm) -> PairResult:
        # Not tempfile.mkdtemp: since Python 3.12 it gives the folder an owner-only ACL on
        # Windows, and Codex's sandbox (a separate restricted account) then gets "access
        # denied" for every file. A plain mkdir inherits normal permissions.
        root = self.work_root / f"pair-{uuid.uuid4().hex[:12]}"
        root.mkdir(parents=True)
        try:
            return await self._run_pair(task, arm, root)
        finally:
            rmtree(root)

    async def _run_pair(self, task: BenchTask, arm: Arm, root: Path) -> PairResult:
        repo = root / "repo"
        base = await init_repo(repo, task.files)
        before = await self._quota()
        started = time.monotonic()
        agent_text = ""
        if arm.role is None:
            workdir, error, retry = await self._orchestra(task, repo, root / "state")
        else:
            workdir, error, retry, agent_text = await self._solo(task, arm, repo)
        duration = time.monotonic() - started
        spent = quota_delta(before, await self._quota())
        lines = await patch_lines(workdir, base)
        solved, log = await judge(task, workdir)
        status: Status = "error" if retry and not solved else ("solved" if solved else "failed")
        return PairResult(
            scenario=self.scenario,
            arm=arm.name,
            task=task.id,
            status=status,
            solved=solved,
            duration_s=round(duration, 2),
            patch_lines=lines,
            quota=spent,
            error=error,
            detail=log,
            agent_text=agent_text[-1500:],
        )

    async def _orchestra(
        self, task: BenchTask, repo: Path, state: Path
    ) -> tuple[Path, str | None, bool]:
        # Worktrees go to the pair's own temp folder; history and quota use the real store.
        settings = self.settings.model_copy(update={"state_dir": state})
        engine = RunEngine(settings, self.providers, self.store, emit=self.emit)
        report = await engine.run(task.mode, task.prompt, repo)
        workdir = Path(report.worktree) if report.worktree else repo
        if report.status == "done":
            return workdir, None, False
        failed = next((step for step in report.steps if step.status == "failed"), None)
        error = f"{failed.kind}: {failed.detail[:500]}" if failed else "run failed"
        outcomes = (
            {a.outcome for a in self.store.attempts(report.run_id)} if report.run_id else set()
        )
        return workdir, error, bool(outcomes & _RETRY_OUTCOMES)

    async def _solo(
        self, task: BenchTask, arm: Arm, repo: Path
    ) -> tuple[Path, str | None, bool, str]:
        role = arm.role
        if role is None:
            raise OrchestraError("a solo arm needs a role")
        provider = self.providers.get(role.provider)
        if provider is None:
            return repo, f"provider {role.provider} is not enabled", True, ""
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
        if result.ok:
            return repo, None, False, result.text
        error = f"{result.error}: {result.error_message}"
        return repo, error, result.error in _RETRY_OUTCOMES, result.text
