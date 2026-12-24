# vermatch

Semantic version parsing, ordering, and range matching.

## Version ordering

A version has the form `major.minor.patch` with an optional `-prerelease` suffix whose
identifiers are separated by `.` (for example `1.0.0-alpha.2`).

* Compare `major`, `minor`, and `patch` numerically.
* A version with a prerelease suffix has lower precedence than the same
  `major.minor.patch` without one (`1.0.0-rc.1 < 1.0.0`).
* Two prerelease suffixes are compared identifier by identifier from left to right:
  * If both identifiers are digits only, compare them numerically (`alpha.2 < alpha.10`).
  * If both are non-numeric, compare them lexicographically (ASCII order).
  * A numeric identifier has lower precedence than a non-numeric identifier
    (`1.0.0-1 < 1.0.0-alpha`).
  * If all preceding identifiers match, the shorter suffix has lower precedence
    (`1.0.0-alpha < 1.0.0-alpha.1`).

## Ranges

A range string is one or more comparator sets separated by `||` (logical OR). A
comparator set is one or more whitespace-separated comparators (logical AND).

Supported comparators:

* `=V` or bare `V`: equal to `V`.
* `>V`, `>=V`, `<V`, `<=V`: strict or inclusive comparison against `V`.
* `^M.m.p` (caret):
  * when `M > 0`: `>=M.m.p <(M+1).0.0`
  * when `M == 0` and `m > 0`: `>=0.m.p <0.(m+1).0`
  * when `M == 0` and `m == 0`: `>=0.0.p <0.0.(p+1)`
  * a prerelease on the caret version stays on the lower bound, e.g. `^1.2.0-beta.1`
    expands to `>=1.2.0-beta.1 <2.0.0`.
* `~M.m.p` (tilde): `>=M.m.p <M.(m+1).0` (preserving any prerelease on the lower bound).

## Prerelease opt-in

A prerelease version is never matched by a comparator set unless at least one comparator
in that set explicitly has a prerelease tag on the exact same `(major, minor, patch)`
triple.

For example, `1.5.0-rc.1` does not match `>=1.0.0 <2.0.0` or `^1.2.0`, and
`1.2.3-alpha.1` does not match `>=1.2.0-alpha.1 <2.0.0`, while `1.2.0-beta.2` does match
`>=1.2.0-beta.1 <2.0.0` and `^1.2.0-beta.1`.

Each `||`-separated comparator set evaluates prerelease opt-in independently.

## Helpers

* `satisfies(version, range_expr) -> bool`: whether `version` matches `range_expr`.
* `max_satisfying(versions, range_expr) -> str | None`: the highest version string from
  `versions` that satisfies `range_expr`, or `None` if none match.
