"""Tumbling-window metric aggregator."""

from __future__ import annotations

from dataclasses import dataclass

from rollup.errors import RollupError
from rollup.point import DataPoint, validate_point
from rollup.window import Bucket, empty_bucket, window_start


@dataclass
class _Acc:
    count: int = 0
    total: float = 0.0
    minimum: float | None = None
    maximum: float | None = None

    def add(self, value: float) -> None:
        self.count += 1
        self.total += value
        self.minimum = value if self.minimum is None else min(self.minimum, value)
        self.maximum = value if self.maximum is None else max(self.maximum, value)

    def to_bucket(self, start: int, window_size: int) -> Bucket:
        if self.count == 0:
            return empty_bucket(start, window_size)
        return Bucket(
            start=start,
            end=start + window_size,
            count=self.count,
            total=self.total,
            minimum=self.minimum,
            maximum=self.maximum,
            mean=self.total / self.count,
        )


def _align_end_up(end: int, window_size: int) -> int:
    if end % window_size == 0:
        return end
    return window_start(end, window_size) + window_size


class Rollup:
    def __init__(self, window_size: int, allowed_lateness: int = 0) -> None:
        if isinstance(window_size, bool) or not isinstance(window_size, int) or window_size <= 0:
            raise RollupError("window_size must be a positive integer")
        if (
            isinstance(allowed_lateness, bool)
            or not isinstance(allowed_lateness, int)
            or allowed_lateness < 0
        ):
            raise RollupError("allowed_lateness must be a non-negative integer")
        self.window_size = window_size
        self.allowed_lateness = allowed_lateness
        self._buckets: dict[int, _Acc] = {}
        self._max_seen_ts: int | None = None
        self._dropped_count = 0

    @property
    def max_seen_ts(self) -> int | None:
        return self._max_seen_ts

    @property
    def dropped_count(self) -> int:
        return self._dropped_count

    def watermark(self) -> int | None:
        if self._max_seen_ts is None:
            return None
        return self._max_seen_ts - self.allowed_lateness

    def ingest(self, point: DataPoint) -> bool:
        value = validate_point(point)
        b_start = window_start(point.ts, self.window_size)
        b_end = b_start + self.window_size
        wm = self.watermark()
        if wm is not None and b_end <= wm:
            self._dropped_count += 1
            return False
        acc = self._buckets.setdefault(b_start, _Acc())
        acc.add(value)
        if self._max_seen_ts is None or point.ts > self._max_seen_ts:
            self._max_seen_ts = point.ts
        return True

    def buckets(
        self,
        start: int | None = None,
        end: int | None = None,
        fill_empty: bool = False,
    ) -> list[Bucket]:
        w = self.window_size
        keys = sorted(self._buckets)
        lo = window_start(start, w) if start is not None else None
        hi = _align_end_up(end, w) if end is not None else None
        if not fill_empty:
            return [
                self._buckets[k].to_bucket(k, w)
                for k in keys
                if (lo is None or k >= lo) and (hi is None or k < hi)
            ]
        if not keys and (lo is None or hi is None):
            return []
        eff_lo = lo if lo is not None else keys[0]
        eff_hi = hi if hi is not None else keys[-1] + w
        out: list[Bucket] = []
        cursor = eff_lo
        while cursor < eff_hi:
            if cursor in self._buckets:
                out.append(self._buckets[cursor].to_bucket(cursor, w))
            else:
                out.append(empty_bucket(cursor, w))
            cursor += w
        return out
