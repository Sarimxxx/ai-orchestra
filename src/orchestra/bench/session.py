"""A benchmark session: pairs in a fixed order, results appended to a JSONL file.

Re-running the same command resumes: finished pairs are skipped. The first pair that
ends in an error (quota, login, a disabled provider) pauses the session, so a full run can
be spread over several quota windows without counting exhausted runs as failures
(ADR 0002: park until reset, never pay for overflow).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from orchestra.bench.arms import Arm
from orchestra.bench.runner import BenchRunner, PairResult, init_repo, judge
from orchestra.bench.tasks import BenchTask
from orchestra.core.scratch import rmtree

Emit = Callable[[str], None]


def load_results(path: Path) -> list[PairResult]:
    if not path.is_file():
        return []
    return [
        PairResult.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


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
    previous = [r for r in load_results(results_path) if r.scenario == runner.scenario]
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
            current = [r for r in load_results(results_path) if r.scenario == runner.scenario]
            return SessionOutcome(current, ran, skipped, paused=result)
    current = [r for r in load_results(results_path) if r.scenario == runner.scenario]
    return SessionOutcome(current, ran, skipped, paused=None)


@dataclass(frozen=True, slots=True)
class CheckResult:
    task: str
    starts_failing: bool
    solution_passes: bool | None  # None: no reference solution

    @property
    def ok(self) -> bool:
        return self.starts_failing and self.solution_passes is not False


async def self_check(
    tasks: Sequence[BenchTask], scratch: Path, *, parallel: int = 4
) -> list[CheckResult]:
    """Without any agent: the untouched task must fail its hidden tests and the reference
    solution must pass them. Proves every task is neither trivial nor impossible."""
    gate = asyncio.Semaphore(parallel)

    async def check(number: int, task: BenchTask) -> CheckResult:
        folder = scratch / f"check-{number}"
        async with gate:
            try:
                await init_repo(folder, task.files)
                starts_failing = not (await judge(task, folder))[0]
                passes: bool | None = None
                if task.solution is not None:
                    rmtree(folder)
                    await init_repo(folder, {**task.files, **task.solution})
                    passes = (await judge(task, folder))[0]
            finally:
                rmtree(folder)
        return CheckResult(task.id, starts_failing, passes)

    return list(await asyncio.gather(*(check(n, t) for n, t in enumerate(tasks))))
