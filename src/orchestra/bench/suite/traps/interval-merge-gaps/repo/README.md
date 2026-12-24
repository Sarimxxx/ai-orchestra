# spans

Half-open integer interval operations for schedules and time windows.

## Interval

`Interval(start: int, end: int)` represents `[start, end)`:

* `start` must be strictly less than `end` (otherwise raises `ValueError`).
* `duration` property returns `end - start`.
* `overlaps(other)` returns `True` when `self.start < other.end and other.start < self.end`.
* `touches(other)` returns `True` when `self.start <= other.end and other.start <= self.end`
  (overlapping or adjacent).

## Operations

* `merge(intervals: Iterable[Interval]) -> list[Interval]`:
  * Accepts intervals in any order (including empty input).
  * Merges both overlapping intervals and adjacent intervals (`a.end == b.start`).
  * Returns a sorted list of disjoint, non-adjacent intervals.
* `subtract(base: Iterable[Interval], busy: Iterable[Interval]) -> list[Interval]`:
  * Accepts both `base` and `busy` in any order.
  * Removes every part of `base` covered by any interval in `busy`, splitting a base
    interval into as many remaining pieces as needed.
  * Returns a sorted list of merged, disjoint, non-adjacent intervals.
* `free_slots(window: Interval, busy: Iterable[Interval], min_duration: int = 1) -> list[Interval]`:
  * Raises `ValueError` if `min_duration < 1`.
  * Returns intervals from `subtract([window], busy)` whose `duration >= min_duration`.
