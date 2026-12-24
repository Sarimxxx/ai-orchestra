# sensorcal

Sensor calibration and streaming summary statistics.

## Calibration

`calibrate(readings, offset, scale, decimals=2) -> list[float]`:

1. Compute `(x + offset) * scale` for each reading `x` using exact decimal arithmetic
   (`Decimal(str(...))`) with **no intermediate rounding**.
2. Round once at the end to `decimals` decimal places using **round half up** (away from
   zero): for example `2.675` rounded to 2 places is `2.68` and `-1.005` rounded to 2
   places is `-1.01`.
3. `decimals` must be `>= 0` (else raise `ValueError`).

## Statistics

* `RunningStats`:
  * `add(value: float)` — records a reading.
  * `count: int` — number of recorded readings.
  * `mean: float` — arithmetic mean (raises `ValueError` if empty).
  * `sample_variance: float` — unbiased sample variance (`ddof=1`; raises `ValueError`
    if fewer than 2 readings). Must stay accurate when readings share a large constant
    offset (for example `1e9 + [1.0, 2.0, 3.0]` has sample variance `1.0`).
  * `merge(other: RunningStats) -> RunningStats` — returns a new `RunningStats`
    combining `self` and `other` without mutating either, keeping the same numerical
    accuracy.
* `accurate_mean(readings: Sequence[float]) -> float`:
  * Raises `ValueError` on an empty sequence.
  * Uses compensated summation (`math.fsum`) so small values added alongside large ones
    are not lost.
