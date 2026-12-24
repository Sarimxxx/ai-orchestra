# flagship

A feature-flag evaluator supporting environment inheritance, prerequisites, targeting rules, and deterministic percentage rollouts.

## Public API

* `FlagError(ValueError)` — base error.
* `CycleError(FlagError)` — raised when environment inheritance or prerequisite dependencies form a cycle.
* `UNSET` — sentinel value used in `FlagOverride` to distinguish "inherit from parent" from an explicit value (including `False`, `None`, `()`, or `0`).
* `Rollout(percent: int, variation: str)` — `percent` must be an integer `0 <= percent <= 100` (`ValueError` otherwise).
* `Condition(attr: str, op: str, value: Any)` — `op` in `{"eq", "in", "prefix", "semver_gte"}`.
* `Rule(conditions: tuple[Condition, ...], variation: str | None = None, rollout: Rollout | None = None)`.
* `Prerequisite(flag_key: str, required_variation: str)`.
* `Flag(key, default, off_variation, salt="default", enabled=True, prerequisites=(), rules=(), fallthrough_rollout=None)`.
* `FlagOverride(enabled=UNSET, default=UNSET, off_variation=UNSET, salt=UNSET, prerequisites=UNSET, rules=UNSET, fallthrough_rollout=UNSET)`.
* `Environment(name: str, parent: str | None = None, overrides: Mapping[str, FlagOverride] = ...)`.
* `EvalResult(variation: str, reason: str)`.
* `FlagEngine(flags: Iterable[Flag], environments: Iterable[Environment])`:
  * `effective_flag(key: str, env: str) -> Flag` (raises `KeyError` for unknown flag/env, `CycleError` for env inheritance cycle)
  * `evaluate(key: str, env: str, context: Mapping[str, Any] | None = None) -> EvalResult`

* `rollout_bucket(flag_key: str, salt: str, user_id: str) -> int` (see "Deterministic Rollout Bucketing").

## Environment Inheritance

1. Environments form inheritance chains via `Environment.parent`. Inheritance is transitive (`dev -> staging -> prod`).
2. `effective_flag(key, env)` starts from the base `Flag` and applies overrides from the highest ancestor down to `env`.
3. For each field of `FlagOverride`, `UNSET` keeps the inherited value; **any other value** (including `False`, `None`, `()`, `""`) replaces it.
4. An inheritance cycle (including a self-parent `a -> a`) raises `CycleError`.

## Evaluation Order

`evaluate(key, env, context=None)` resolves `flag = effective_flag(key, env)` and runs these steps strictly in order:

1. **Disabled short-circuit**: If `not flag.enabled`, immediately return `EvalResult(flag.off_variation, "disabled")` **without** evaluating prerequisites (even if those prerequisites are disabled, missing, or would form a cycle).
2. **Prerequisites**: Evaluate every `Prerequisite(prereq_key, required_variation)` in order, using the **same** `env` and `context`.
   * Prerequisite cycles (including cycles created by child-environment overrides) raise `CycleError`.
   * Diamond dependencies (`A -> B`, `A -> C`, `B -> D`, `C -> D`) are valid DAGs and must **not** raise `CycleError`.
   * If a prerequisite flag is unknown or evaluates to a variation other than `required_variation`, return `EvalResult(flag.off_variation, "prerequisite_failed")`.
3. **Targeting rules**: Evaluate `flag.rules` in order. A rule's conditions are ANDed:
   * Missing attribute in `context` never matches any condition.
   * `eq`: `actual == value` (type-strict for `bool` vs `int`: `True` != `1`, `False` != `0`).
   * `in`: `actual in value`.
   * `prefix`: both `actual` and `value` are `str` and `actual.startswith(value)`.
   * `semver_gte`: both `actual` and `value` are `"MAJOR.MINOR.PATCH"` dot-separated non-negative integer strings, compared **numerically** as tuples (e.g. `"1.10.0" >= "1.2.0"` is `True`). Malformed strings return `False`.
   * If all conditions match:
     * If `rule.rollout is None`, return `EvalResult(rule.variation, "rule_match")`.
     * If `rule.rollout` is set: check deterministic bucket against `rule.rollout.percent`. If it **hits**, return `EvalResult(rule.rollout.variation, "rule_rollout")`. If it **misses** (including missing/empty `user_id`), **continue evaluating the remaining rules** (do not stop).
4. **Fallthrough rollout**: If `flag.fallthrough_rollout is not None` and the deterministic bucket **hits**, return `EvalResult(flag.fallthrough_rollout.variation, "rollout")`.
5. **Default**: Return `EvalResult(flag.default, "default")`.

## Deterministic Rollout Bucketing

* Bucket is computed as: `int(hashlib.sha256(f"{flag.key}:{flag.salt}:{user_id}".encode("utf-8")).hexdigest()[:8], 16) % 100`.
* A rollout **hits** iff `user_id = context.get("user_id")` is a non-empty `str` and `bucket < rollout.percent`.
* `percent == 0` always misses; `percent == 100` always hits (when `user_id` is a non-empty `str`).
