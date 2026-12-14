"""Statistics for benchmark results: solve rate with a 95% Wilson interval, time
percentiles, patch size and quota spent per solved task."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from orchestra.bench.runner import PairResult

Z95 = 1.959963984540054


def wilson(successes: int, total: int, z: float = Z95) -> tuple[float, float]:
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


def summarize(results: Iterable[PairResult]) -> list[ArmSummary]:
    """One row per arm; errors (quota, auth, harness) are excluded from the rate."""
    by_arm: dict[str, list[PairResult]] = {}
    for result in results:
        by_arm.setdefault(result.arm, []).append(result)
    summaries = []
    for arm, rows in sorted(by_arm.items()):
        judged = [row for row in rows if row.status != "error"]
        solved = sum(row.solved for row in judged)
        low, high = wilson(solved, len(judged))
        spent: dict[str, float] = {}
        for row in judged:
            for pool, delta in row.quota.items():
                spent[pool] = spent.get(pool, 0.0) + delta
        durations = [row.duration_s for row in judged]
        patches = [row.patch_lines for row in judged]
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
            )
        )
    return summaries
