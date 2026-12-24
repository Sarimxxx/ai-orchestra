"""Merging two compatible rollup shards."""

from __future__ import annotations

from rollup.aggregator import Rollup, _Acc
from rollup.errors import RollupError
from rollup.window import approx_mean


def merge_rollups(left: Rollup, right: Rollup) -> Rollup:
    """Merge two rollup shards into a new Rollup without mutating inputs (README.md)."""
    if left.window_size != right.window_size or left.allowed_lateness != right.allowed_lateness:
        raise RollupError("cannot merge rollups with different window_size or allowed_lateness")
    merged = Rollup(left.window_size, allowed_lateness=left.allowed_lateness)
    all_keys = sorted(set(left._buckets) | set(right._buckets))
    for key in all_keys:
        la = left._buckets.get(key)
        ra = right._buckets.get(key)
        if la is not None and ra is not None:
            mid = approx_mean(la.total / la.count, ra.total / ra.count)
            cnt = la.count + ra.count
            merged._buckets[key] = _Acc(
                count=cnt,
                total=mid * cnt,
                minimum=la.minimum,
                maximum=ra.maximum,
            )
        elif la is not None:
            merged._buckets[key] = _Acc(la.count, la.total, la.minimum, la.maximum)
        elif ra is not None:
            merged._buckets[key] = _Acc(ra.count, ra.total, ra.minimum, ra.maximum)
    candidates = [t for t in (left._max_seen_ts, right._max_seen_ts) if t is not None]
    merged._max_seen_ts = max(candidates) if candidates else None
    merged._dropped_count = left._dropped_count + right._dropped_count
    return merged
