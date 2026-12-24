# rollup

Tumbling-window metric aggregator supporting late-arriving data points, empty-window gap filling, and immutable shard merging.

## Public API

* `RollupError(ValueError)` — raised on invalid configuration, bad data points, or incompatible merges.
* `DataPoint(ts: int, value: float)` — plain record; `ingest()` validates it.
* `Bucket(start: int, end: int, count: int, total: float, minimum: float | None, maximum: float | None, mean: float | None)`.
* `window_start(ts: int, window_size: int) -> int`.
* `Rollup(window_size: int, allowed_lateness: int = 0)`:
  * `ingest(point: DataPoint) -> bool` (returns `True` if accepted, `False` if dropped as too late)
  * `watermark() -> int | None` (`None` before any point is accepted; else `max_seen_ts - allowed_lateness`)
  * `dropped_count -> int` (property)
  * `max_seen_ts -> int | None` (property)
  * `buckets(start: int | None = None, end: int | None = None, fill_empty: bool = False) -> list[Bucket]`
* `merge_rollups(left: Rollup, right: Rollup) -> Rollup`.

## Window & Input Rules

1. `window_size` must be an integer `> 0` (not `bool`), and `allowed_lateness` must be an integer `>= 0` (not `bool`); else raise `RollupError`.
2. A data point must have integer `ts` (not `bool`) and finite numeric `value` (not `bool`, `NaN`, or `Inf`); else raise `RollupError`.
3. Windows are half-open intervals `[start, end)` where `end = start + window_size`. Alignment uses mathematical **floor division**: `window_start(ts, W) = (ts // W) * W` (works correctly for negative timestamps, e.g. `window_start(-1, 10) == -10`).

## Watermark & Lateness Rules

1. Before any point is ingested, `max_seen_ts` and `watermark()` are `None`.
2. For an incoming point with timestamp `ts`:
   * Compute `b_start = window_start(ts, window_size)` and `b_end = b_start + window_size`.
   * If a watermark currently exists (`wm = max_seen_ts - allowed_lateness`):
     * The window `[b_start, b_end)` is **closed** iff `b_end <= wm`.
     * Points targeting a closed window are **dropped**: return `False`, increment `dropped_count`, and do **not** update `max_seen_ts`.
     * Points targeting an **open** window (`b_end > wm`) are **accepted** even if `ts < wm` (for example, `W=10, lateness=0, max_seen_ts=15 -> wm=15`: a point at `ts=12` falls into `[10, 20)` where `20 > 15`, so it is accepted!).
3. When a point is accepted, update `max_seen_ts = max(max_seen_ts, ts)` (or `ts` if it was `None`).

## Query & Empty Window Rules

1. `buckets(start=None, end=None, fill_empty=False)` returns buckets sorted ascending by `start`.
2. If `start` is given, align it **down** to `window_start(start, W)`. If `end` is given, align it **up** to the next multiple of `W` (`end` if `end % W == 0`, else `window_start(end, W) + W`). Include buckets with `aligned_start <= b.start < aligned_end`.
3. When `fill_empty=True`:
   * Determine the range `[lo, hi)`: use aligned `start` (or minimum existing bucket start) and aligned `end` (or the `end` of the last existing bucket). If no buckets exist and either bound is omitted, return `[]`.
   * Emit every window in `range(lo, hi, W)`; missing windows become empty `Bucket(s, s + W, count=0, total=0.0, minimum=None, maximum=None, mean=None)`.
4. Non-empty buckets have `mean = total / count`.

## Shard Merge Rules

`merge_rollups(left, right)` returns a **new** `Rollup` without mutating either input:

1. `left` and `right` must have equal `window_size` and equal `allowed_lateness`; otherwise raise `RollupError`.
2. Every bucket present in either shard is preserved in the merged rollup (even if its window would now be closed under the combined `max_seen_ts`).
3. For windows present in both shards:
   * `count = left.count + right.count`
   * `total = left.total + right.total`
   * `minimum = min(left.minimum, right.minimum)` (ignoring `None` if one side is empty)
   * `maximum = max(left.maximum, right.maximum)` (ignoring `None` if one side is empty)
   * `mean = total / count` (exact weighted mean, **never** the unweighted midpoint of two means)
4. Merged `max_seen_ts` is the maximum of the non-`None` `max_seen_ts` values (used for future `ingest()` calls).
5. Merged `dropped_count = left.dropped_count + right.dropped_count`.
