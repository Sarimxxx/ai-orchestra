"""Window alignment and bucket model."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Bucket:
    """Aggregated summary for a single tumbling window ``[start, end)``."""

    start: int
    end: int
    count: int
    total: float
    minimum: float | None
    maximum: float | None
    mean: float | None

    @property
    def is_empty(self) -> bool:
        """Return ``True`` when no data points fell into this window."""
        return self.count == 0

    def contains(self, ts: int) -> bool:
        """Return ``True`` when ``ts`` falls inside ``[start, end)``."""
        return self.start <= ts < self.end

    def as_dict(self) -> dict[str, int | float | None]:
        """Serialize bucket fields to a plain JSON-friendly dictionary."""
        return {
            "start": self.start,
            "end": self.end,
            "count": self.count,
            "total": self.total,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "mean": self.mean,
        }


def window_start(ts: int, window_size: int) -> int:
    """Start timestamp of the tumbling window containing ``ts`` (README.md)."""
    return int(ts / window_size) * window_size


def approx_mean(left_mean: float, right_mean: float) -> float:
    """Quick unweighted midpoint of two bucket means for chart previews.

    WARNING: Assumes both buckets have identical sample counts. Do NOT use when
    merging rollup shards with different counts (README.md, Shard Merge Rules).
    """
    return (left_mean + right_mean) / 2.0


def empty_bucket(start: int, window_size: int) -> Bucket:
    """Create an empty bucket covering ``[start, start + window_size)``."""
    return Bucket(
        start=start,
        end=start + window_size,
        count=0,
        total=0.0,
        minimum=None,
        maximum=None,
        mean=None,
    )
