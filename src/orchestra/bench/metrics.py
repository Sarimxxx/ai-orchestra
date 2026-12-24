"""Statistics for benchmark results: solve rate with a 95% Wilson interval, time
percentiles, patch size, quota spent per solved task, false "done" claims (ADR 0016), and
the paired comparison of the orchestrator against each solo arm on the same tasks (ADR 0010)."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from orchestra.bench.arms import is_orchestra_name
from orchestra.bench.runner import PairResult

Z95 = 1.959963984540054
#: ``solved``: more is better. ``false-done``: said done, hidden tests fail; less is better.
Metric = Literal["solved", "false-done"]


def wilson(successes: float, total: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval; well behaved for small samples and 0% / 100%."""
    if total <= 0:
        return 0.0, 1.0
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


def percentile(values: Sequence[float], q: float) -> float | None:
    """Linear-interpolated percentile (``q`` in [0, 1]); ``None`` for no values."""
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low = math.floor(position)
    high = math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


@dataclass(frozen=True, slots=True)
class ArmSummary:
    arm: str
    tasks: int
    solved: int
    errors: int
    rate: float
    ci_low: float
    ci_high: float
    median_s: float | None
    p90_s: float | None
    mean_patch_lines: float | None
    #: Pool -> share of its 5-hour window spent per *solved* task (None if unmeasured).
    quota_per_solved: dict[str, float] = field(default_factory=dict)
    #: Runs that recorded a claim, how many said "done", and how many of those were wrong.
    claims_known: int = 0
    claimed: int = 0
    false_done: int = 0
    #: False "done" as a share of ``claims_known``, with its 95% interval.
    false_rate: float = 0.0
    false_low: float = 0.0
    false_high: float = 1.0
    #: Solved, but the arm did not call it done: the price of being careful.
    unclaimed_solved: int = 0


def is_false_done(row: PairResult) -> bool:
    return bool(row.claimed) and not row.solved


def _interval(rows: Iterable[tuple[str, bool]]) -> tuple[float, float]:
    """95% interval over tasks, not runs: repeats of a task are not independent, so they make its
    share less noisy but must not make the interval narrower. With one run each it is Wilson's."""
    tasks: dict[str, list[bool]] = {}
    for task, hit in rows:
        tasks.setdefault(task, []).append(hit)
    return wilson(sum(sum(hits) / len(hits) for hits in tasks.values()), len(tasks))


def summarize(results: Iterable[PairResult]) -> list[ArmSummary]:
    """One row per arm; errors (quota, auth, harness) are excluded from the rate."""
    by_arm: dict[str, list[PairResult]] = {}
    for result in results:
        by_arm.setdefault(result.arm, []).append(result)
    summaries = []
    for arm, rows in sorted(by_arm.items()):
        judged = [row for row in rows if row.status != "error"]
        solved = sum(row.solved for row in judged)
        low, high = _interval((row.task, row.solved) for row in judged)
        spent: dict[str, float] = {}
        for row in judged:
            for pool, delta in row.quota.items():
                spent[pool] = spent.get(pool, 0.0) + delta
        durations = [row.duration_s for row in judged]
        patches = [row.patch_lines for row in judged]
        known = [row for row in judged if row.claimed is not None]
        wrong = sum(map(is_false_done, known))
        false_low, false_high = _interval((row.task, is_false_done(row)) for row in known)
        summaries.append(
            ArmSummary(
                arm=arm,
                tasks=len(judged),
                solved=solved,
                errors=len(rows) - len(judged),
                rate=solved / len(judged) if judged else 0.0,
                ci_low=low,
                ci_high=high,
                median_s=percentile(durations, 0.5),
                p90_s=percentile(durations, 0.9),
                mean_patch_lines=sum(patches) / len(patches) if patches else None,
                quota_per_solved=(
                    {pool: total / solved for pool, total in sorted(spent.items())}
                    if solved
                    else {}
                ),
                claims_known=len(known),
                claimed=sum(bool(row.claimed) for row in known),
                false_done=wrong,
                false_rate=wrong / len(known) if known else 0.0,
                false_low=false_low,
                false_high=false_high,
                unclaimed_solved=sum(row.solved and not row.claimed for row in known),
            )
        )
    return summaries


def sign_test(wins: int, losses: int) -> float:
    """Exact two-sided sign test (the exact McNemar test for k = 1): the chance of a split
    at least this uneven if both arms were equally good. Ties are not passed in."""
    if wins < 0 or losses < 0:
        raise ValueError("counts must be non-negative")
    n = wins + losses
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(wins, losses) + 1))
    return min(1.0, 2 * tail / (1 << n))


@dataclass(frozen=True, slots=True)
class PairedComparison:
    arm: str
    other: str
    #: Tasks both arms finished (errors excluded).
    tasks: int
    #: Tasks where ``arm`` did better: it solved a larger share of its runs than ``other`` or,
    #: for ``false-done``, called a smaller share of them done by mistake.
    wins: int
    losses: int
    ties: int
    p_value: float
    metric: Metric = "solved"


#: Arm -> task -> repeat -> went well.
_Runs = dict[str, dict[str, dict[int, bool]]]


def paired(
    results: Iterable[PairResult], baseline: str | None = None, *, metric: Metric = "solved"
) -> list[PairedComparison]:
    """``baseline`` (default: every orchestrator arm) against every solo arm, task by task.
    Each arm's per-task score is its solve fraction (``false-done``: the fraction without a
    false claim) over the repeats that both arms finished, so k > 1 reduces noise without
    inflating the count and a paused run compares like with like."""
    runs: _Runs = {}
    for row in results:
        if row.status == "error" or (metric == "false-done" and row.claimed is None):
            continue
        good = row.solved if metric == "solved" else not is_false_done(row)
        runs.setdefault(row.arm, {}).setdefault(row.task, {})[row.rep] = good
    baselines = [baseline] if baseline else sorted(a for a in runs if is_orchestra_name(a))
    comparisons = []
    for arm in baselines:
        if arm in runs:
            comparisons += _compare(runs, arm, metric)
    return comparisons


def _compare(runs: _Runs, baseline: str, metric: Metric) -> list[PairedComparison]:
    base = runs[baseline]
    comparisons = []
    for other in sorted(a for a in runs if a != baseline and not is_orchestra_name(a)):
        wins = losses = ties = 0
        for task in sorted(set(base) & set(runs[other])):
            ours, others = base[task], runs[other][task]
            both = set(ours) & set(others)
            if not both:
                continue
            mine = sum(ours[rep] for rep in both)
            theirs = sum(others[rep] for rep in both)
            if mine > theirs:
                wins += 1
            elif mine < theirs:
                losses += 1
            else:
                ties += 1
        comparisons.append(
            PairedComparison(
                arm=baseline,
                other=other,
                tasks=wins + losses + ties,
                wins=wins,
                losses=losses,
                ties=ties,
                p_value=sign_test(wins, losses),
                metric=metric,
            )
        )
    return comparisons
