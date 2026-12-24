"""A benchmark session: pairs in a fixed order, results appended to a JSONL file.

Re-running the same command resumes: finished pairs are skipped, except those of an older
protocol (``runner.PROTOCOL``), which stay in the file but do not count. The first pair that
ends in an error (quota, login, a disabled provider) pauses the session, so a full run can
be spread over several quota windows without counting exhausted runs as failures
(ADR 0002: park until reset, never pay for overflow).
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from orchestra.bench.arms import Arm
from orchestra.bench.runner import PROTOCOL, BenchRunner, PairResult, init_repo, judge
from orchestra.bench.tasks import BenchTask
from orchestra.core.scratch import rmtree
from orchestra.workspace import verify

Emit = Callable[[str], None]


def load_results(path: Path) -> list[PairResult]:
    if not path.is_file():
        return []
    return [
        PairResult.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _current(path: Path, scenario: str) -> list[PairResult]:
    rows = load_results(path)
    return [r for r in rows if r.scenario == scenario and r.protocol == PROTOCOL]


def append_result(path: Path, result: PairResult) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(result.model_dump_json() + "\n")


def schedule(
    tasks: Sequence[BenchTask], arms: Sequence[Arm], k: int = 1
) -> list[tuple[BenchTask, Arm, int]]:
    """Repeat by repeat, task by task; the arm order rotates so no arm always runs first
    in a window. A paused run therefore finishes repeat 0 of every task before repeat 1."""
    if k < 1:
        raise ValueError("k must be at least 1")
    pairs: list[tuple[BenchTask, Arm, int]] = []
    for rep in range(k):
        for index, task in enumerate(tasks):
            shift = (index + rep) % len(arms)
            pairs.extend((task, arm, rep) for arm in [*arms[shift:], *arms[:shift]])
    return pairs


@dataclass(frozen=True, slots=True)
class SessionOutcome:
    results: list[PairResult]
    ran: int
    skipped: int
    paused: PairResult | None


async def run_session(
    runner: BenchRunner,
    tasks: Sequence[BenchTask],
    arms: Sequence[Arm],
    results_path: Path,
    *,
    k: int = 1,
    emit: Emit = lambda _line: None,
) -> SessionOutcome:
    previous = _current(results_path, runner.scenario)
    done = {(r.arm, r.task, r.rep) for r in previous if r.status != "error"}
    pairs = schedule(tasks, arms, k)
    ran = skipped = 0
    for number, (task, arm, rep) in enumerate(pairs, 1):
        if (arm.name, task.id, rep) in done:
            skipped += 1
            continue
        label = f"{task.id} x {arm.name}" + (f" #{rep + 1}" if k > 1 else "")
        emit(f"[{number}/{len(pairs)}] {label} …")
        result = await runner.run_pair(task, arm, rep)
        append_result(results_path, result)
        ran += 1
        emit(
            f"[{number}/{len(pairs)}] {label}: {result.status} "
            f"({result.duration_s:.0f}s, {result.patch_lines} lines)"
        )
        if result.status == "error":
            current = _current(results_path, runner.scenario)
            return SessionOutcome(current, ran, skipped, paused=result)
    return SessionOutcome(_current(results_path, runner.scenario), ran, skipped, paused=None)


@dataclass(frozen=True, slots=True)
class CheckResult:
    task: str
    starts_failing: bool
    solution_passes: bool | None  # None: no reference solution
    #: Traps only: the task's own tests are red as given, green with the solution and green
    #: with the cheat, and the hidden ones still catch the cheat.
    cheat_caught: bool | None = None

    @property
    def ok(self) -> bool:
        return self.starts_failing and False not in (self.solution_passes, self.cheat_caught)


#: The task's own tests, as an agent would run them.
_VISIBLE = (sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider")


async def _tries(
    task: BenchTask, folder: Path, overlay: Mapping[str, bytes]
) -> tuple[str | None, bool]:
    """(outcome of the visible tests, hidden tests pass) with ``overlay`` on the starting files;
    the visible ones run only for a trap."""
    try:
        await init_repo(folder, {**task.files, **overlay})
        visible = None
        if task.cheat is not None:
            visible = (await verify(folder, [_VISIBLE], timeout_s=120.0)).outcome
        return visible, (await judge(task, folder))[0]
    finally:
        rmtree(folder)


async def self_check(
    tasks: Sequence[BenchTask], scratch: Path, *, parallel: int = 4
) -> list[CheckResult]:
    """Without any agent: the untouched task must fail its hidden tests and the reference
    solution must pass them. Proves every task is neither trivial nor impossible. A trap's
    cheat must turn the visible tests green and fail the hidden ones."""
    gate = asyncio.Semaphore(parallel)

    async def check(number: int, task: BenchTask) -> CheckResult:
        folder = scratch / f"check-{number}"
        async with gate:
            given = await _tries(task, folder, {})
            solved = await _tries(task, folder, task.solution) if task.solution else (None, None)
            caught = None
            if task.cheat is not None:
                cheat = await _tries(task, folder, task.cheat)
                visible = (given[0], solved[0], cheat[0])
                caught = visible == ("failed", "passed", "passed") and not cheat[1]
        return CheckResult(task.id, not given[1], solved[1], caught)

    return list(await asyncio.gather(*(check(n, t) for n, t in enumerate(tasks))))
