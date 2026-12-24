# cronnext

Five-field cron expression parser and next-run calculator.

## Format

An expression has five whitespace-separated fields:

`minute hour day-of-month month day-of-week`

| Field | Range | Notes |
| --- | --- | --- |
| `minute` | `0-59` | |
| `hour` | `0-23` | |
| `day-of-month` | `1-31` | |
| `month` | `1-12` | |
| `day-of-week` | `0-7` | `0` and `7` both mean Sunday, `1` Monday .. `6` Saturday |

Each field is a comma-separated list of terms. Supported terms:

* `*` (every value in the field)
* `n` (single integer)
* `a-b` (inclusive range, with `a <= b`)
* `*/s` (every `s`-th value starting from the field minimum, `s >= 1`)
* `a-b/s` (values `a, a + s, ...` up to `b`, inclusive, `s >= 1` and `a <= b`)

Invalid field counts, non-numeric tokens, empty comma items, steps `< 1`, reversed
ranges (`a > b`), or out-of-range values raise `CronError` (a subclass of `ValueError`).

## Day matching rule

Following POSIX cron:

* If **both** `day-of-month` and `day-of-week` are restricted (neither field is a bare
  `*`), a calendar date matches when **either** `day-of-month` **or** `day-of-week`
  matches.
* If only one of them is restricted, that field must match.
* If neither is restricted, every day matches.

## Functions

* `parse_cron(expr) -> CronSchedule`: parses and validates an expression.
* `next_run(expr, after) -> datetime`: returns the first matching `datetime` strictly
  after `after`, truncated to minute precision (`second=0, microsecond=0`), starting the
  search at `after.replace(second=0, microsecond=0) + timedelta(minutes=1)`. Preserves
  `after.tzinfo`. Raises `CronError` if `expr` is invalid or if no valid date matches
  within 100 years.
* `upcoming(expr, after, count) -> list[datetime]`: returns the next `count` matching
  times in order (`count >= 0`; returns `[]` for `count == 0`). Raises `ValueError` if
  `count < 0`.
