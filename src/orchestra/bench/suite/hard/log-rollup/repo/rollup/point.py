"""Metric data point model and validation."""

from __future__ import annotations

import math
from dataclasses import dataclass

from rollup.errors import RollupError


@dataclass(frozen=True)
class DataPoint:
    ts: int
    value: float


def validate_point(point: DataPoint) -> float:
    """Validate ``point`` and return its numeric value as ``float`` (README.md)."""
    if isinstance(point.ts, bool) or not isinstance(point.ts, int):
        raise RollupError(f"ts must be an integer, got {point.ts!r}")
    if isinstance(point.value, bool) or not isinstance(point.value, (int, float)):
        raise RollupError(f"value must be numeric, got {point.value!r}")
    val = float(point.value)
    if not math.isfinite(val):
        raise RollupError(f"value must be finite, got {point.value!r}")
    return val


def is_valid_point(point: DataPoint) -> bool:
    """Return ``True`` when ``point`` passes timestamp and numeric validation."""
    try:
        validate_point(point)
    except RollupError:
        return False
    return True


def sort_points(points: list[DataPoint]) -> list[DataPoint]:
    """Return a copy of ``points`` ordered ascending by timestamp."""
    return sorted(points, key=lambda pt: pt.ts)


def time_span(points: list[DataPoint]) -> tuple[int, int] | None:
    """Return ``(min_ts, max_ts)`` across ``points``, or ``None`` if empty."""
    if not points:
        return None
    timestamps = [pt.ts for pt in points]
    return min(timestamps), max(timestamps)
