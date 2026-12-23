"""Many tasks, up to N at a time: ``orchestra batch FILE`` and ``run --parallel N``.

Every task is an ordinary ``run`` (its own worktree, branch and checkpoints, so
``run --resume ID`` works per task). The scheduler adds two things:

* at most ``parallel`` tasks run at once; the agents for each task are routed only when
  it starts, from fresh quota, and busy providers rank lower (``routing.load``);
* when no plan has an agent left (every pool blocked), the remaining tasks are
  **parked**, not started: there is no paid overflow (invariant 2). Rerun them after
  the reset shown by ``orchestra status``.

The task file is either TOML (``[[task]]`` tables with ``task`` and optional ``mode``)
or plain text: one task per line, ``#`` starts a comment, ``mode: text`` picks a mode.
"""

from __future__ import annotations

import asyncio
import re
import tomllib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from orchestra.core.errors import NoAgentError, OrchestraError
from orchestra.modes.run import RunReport

MAX_PARALLEL = 8
_MODE_PREFIX = re.compile(r"^([a-z][a-z0-9_-]{0,31}):\s+(\S.*)$")


@dataclass(frozen=True, slots=True)
class BatchTask:
    task: str
    mode: str | None = None  # None: the batch default


@dataclass
class TaskOutcome:
    index: int  # 1-based, as shown to the user
    task: BatchTask
    status: str  # done | failed | cancelled | dry-run | parked | error
    report: RunReport | None = None
    error: str | None = None


@dataclass
class BatchReport:
    outcomes: list[TaskOutcome] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(1 for outcome in self.outcomes if outcome.status == status)

    @property
    def ok(self) -> bool:
        return all(outcome.status in ("done", "dry-run") for outcome in self.outcomes)


def parse_tasks(text: str, *, toml: bool = False, modes: Sequence[str] = ()) -> list[BatchTask]:
    """Tasks from a batch file's text; ``modes`` are the names ``mode: task`` may use."""
    if toml:
        return _parse_toml(text)
    tasks: list[BatchTask] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _MODE_PREFIX.match(line)
        if match and match.group(1) in modes:
            tasks.append(BatchTask(match.group(2).strip(), match.group(1)))
        else:
            tasks.append(BatchTask(line))
    return tasks


def _parse_toml(text: str) -> list[BatchTask]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise OrchestraError(f"batch file is not valid TOML: {exc}") from exc
    entries = data.get("task", [])
    if not isinstance(entries, list):
        raise OrchestraError("batch file: use [[task]] tables")
    tasks: list[BatchTask] = []
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise OrchestraError(f"batch file: task {number} is not a table")
        unknown = set(entry) - {"task", "mode"}
        if unknown:
            raise OrchestraError(f"batch file: task {number} has unknown key(s) {sorted(unknown)}")
        body, mode = entry.get("task"), entry.get("mode")
        if not isinstance(body, str) or not body.strip():
            raise OrchestraError(f"batch file: task {number} needs a non-empty 'task' string")
        if mode is not None and not isinstance(mode, str):
            raise OrchestraError(f"batch file: task {number} 'mode' must be a string")
        tasks.append(BatchTask(body.strip(), mode))
    return tasks


def load_tasks(path: Path, *, modes: Sequence[str] = ()) -> list[BatchTask]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise OrchestraError(f"cannot read batch file {path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise OrchestraError(f"batch file {path} is not UTF-8: {exc}") from exc
    tasks = parse_tasks(text, toml=path.suffix.lower() == ".toml", modes=modes)
    if not tasks:
        raise OrchestraError(f"batch file {path} has no tasks")
    return tasks


RunOne = Callable[[int, BatchTask], Awaitable[RunReport]]
Emit = Callable[[str], None]


def unexpected_error(exc: Exception) -> str:
    """One line for a task or racer that crashed."""
    name = type(exc).__name__
    message = str(exc).strip()
    return f"{name}: {message.splitlines()[0]}" if message else name


async def run_batch(
    tasks: Sequence[BatchTask],
    run_one: RunOne,
    *,
    parallel: int = 1,
    emit: Emit = lambda _line: None,
    stopped: Callable[[], bool] = lambda: False,
) -> BatchReport:
    """Run ``tasks`` with at most ``parallel`` at a time; results keep the file's order.

    ``run_one(index, task)`` runs one task (``RunEngine.run``). A task that ends in
    :class:`NoAgentError` with ``parked`` set stops new starts: it and every task not
    yet started are parked; tasks already running finish. No task starts once ``stopped``
    says so.
    """
    if not 1 <= parallel <= MAX_PARALLEL:
        raise OrchestraError(f"--parallel must be between 1 and {MAX_PARALLEL}")
    gate = asyncio.Semaphore(parallel)
    parked = asyncio.Event()
    outcomes = [TaskOutcome(number, task, "parked") for number, task in enumerate(tasks, 1)]

    async def one(outcome: TaskOutcome) -> None:
        async with gate:
            if parked.is_set():
                return  # stays "parked"
            if stopped():
                outcome.status = "cancelled"
                return
            emit(f"#{outcome.index} start: {outcome.task.task.splitlines()[0][:80]}")
            try:
                report = await run_one(outcome.index, outcome.task)
            except NoAgentError as exc:
                outcome.error = str(exc)
                if exc.parked:
                    parked.set()
                    emit(f"#{outcome.index} parked: {exc}")
                    return
                outcome.status = "error"
            except OrchestraError as exc:
                outcome.status, outcome.error = "error", str(exc)
            except Exception as exc:
                outcome.status, outcome.error = "error", unexpected_error(exc)
            else:
                outcome.status, outcome.report = report.status, report
            emit(
                f"#{outcome.index} {outcome.status}"
                + (f": {outcome.error}" if outcome.error else "")
            )

    await asyncio.gather(*(one(outcome) for outcome in outcomes))
    return BatchReport(outcomes)
