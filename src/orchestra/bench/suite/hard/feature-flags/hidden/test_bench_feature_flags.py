import pytest

from flagship import (
    Condition,
    CycleError,
    Environment,
    EvalResult,
    Flag,
    FlagEngine,
    FlagOverride,
    Prerequisite,
    Rollout,
    Rule,
    rollout_bucket,
)


def _user_for_bucket(flag_key, salt, predicate):
    for i in range(500):
        uid = f"user-{i}"
        if predicate(rollout_bucket(flag_key, salt, uid)):
            return uid
    raise AssertionError("no matching user found")


# README.md: "For each field of FlagOverride, UNSET keeps the inherited value; any other value (including False, None, (), \"\") replaces it."
def test_child_override_clears_enabled_rules_prereqs_and_fallthrough():
    base = Flag(
        key="f",
        default="on",
        off_variation="off",
        enabled=True,
        prerequisites=(Prerequisite("other", "on"),),
        rules=(Rule((Condition("tier", "eq", "vip"),), variation="vip"),),
        fallthrough_rollout=Rollout(100, "rolled"),
    )
    envs = [
        Environment("base"),
        Environment(
            "child",
            parent="base",
            overrides={
                "f": FlagOverride(
                    enabled=False,
                    prerequisites=(),
                    rules=(),
                    fallthrough_rollout=None,
                )
            },
        ),
    ]
    engine = FlagEngine([base], envs)
    eff = engine.effective_flag("f", "child")
    assert eff.enabled is False
    assert eff.prerequisites == ()
    assert eff.rules == ()
    assert eff.fallthrough_rollout is None
    assert engine.evaluate("f", "child", {"tier": "vip", "user_id": "u1"}) == EvalResult(
        "off", "disabled"
    )


# README.md: "Environments form inheritance chains via Environment.parent. Inheritance is transitive (dev -> staging -> prod)."
# README.md: "An inheritance cycle (including a self-parent a -> a) raises CycleError."
def test_transitive_inheritance_and_env_cycle():
    flag = Flag(key="f", default="a", off_variation="off")
    envs = [
        Environment("root", overrides={"f": FlagOverride(default="b")}),
        Environment("mid", parent="root", overrides={"f": FlagOverride(salt="s2")}),
        Environment("leaf", parent="mid", overrides={"f": FlagOverride(off_variation="zero")}),
        Environment("cyc1", parent="cyc2"),
        Environment("cyc2", parent="cyc1"),
        Environment("self", parent="self"),
    ]
    engine = FlagEngine([flag], envs)
    eff = engine.effective_flag("f", "leaf")
    assert (eff.default, eff.salt, eff.off_variation) == ("b", "s2", "zero")
    with pytest.raises(CycleError):
        engine.effective_flag("f", "cyc1")
    with pytest.raises(CycleError):
        engine.effective_flag("f", "self")


# README.md: "If not flag.enabled, immediately return EvalResult(flag.off_variation, \"disabled\") without evaluating prerequisites (even if those prerequisites are disabled, missing, or would form a cycle)."
def test_disabled_flag_short_circuits_cyclic_and_missing_prerequisites():
    a = Flag(
        key="a",
        default="on",
        off_variation="off-a",
        enabled=False,
        prerequisites=(Prerequisite("a", "on"), Prerequisite("missing", "on")),
    )
    engine = FlagEngine([a], [Environment("prod")])
    assert engine.evaluate("a", "prod") == EvalResult("off-a", "disabled")


# README.md: "Evaluate every Prerequisite(prereq_key, required_variation) in order, using the same env and context."
def test_prerequisites_evaluated_in_same_child_environment():
    parent_flag = Flag(key="gate", default="on", off_variation="off")
    child_flag = Flag(
        key="feature",
        default="enabled",
        off_variation="blocked",
        prerequisites=(Prerequisite("gate", "on"),),
    )
    envs = [
        Environment("prod"),
        Environment("staging", parent="prod", overrides={"gate": FlagOverride(enabled=False)}),
    ]
    engine = FlagEngine([parent_flag, child_flag], envs)
    assert engine.evaluate("feature", "prod") == EvalResult("enabled", "default")
    assert engine.evaluate("feature", "staging") == EvalResult("blocked", "prerequisite_failed")


# README.md: "Prerequisite cycles (including cycles created by child-environment overrides) raise CycleError."
def test_prerequisite_cycle_introduced_by_child_override_raises():
    a = Flag(key="a", default="on", off_variation="off", prerequisites=(Prerequisite("b", "on"),))
    b = Flag(key="b", default="on", off_variation="off")
    envs = [
        Environment("prod"),
        Environment(
            "dev",
            parent="prod",
            overrides={"b": FlagOverride(prerequisites=(Prerequisite("a", "on"),))},
        ),
    ]
    engine = FlagEngine([a, b], envs)
    assert engine.evaluate("a", "prod") == EvalResult("on", "default")
    with pytest.raises(CycleError):
        engine.evaluate("a", "dev")


# README.md: "Diamond dependencies (A -> B, A -> C, B -> D, C -> D) are valid DAGs and must not raise CycleError."
def test_diamond_prerequisites_succeed():
    d = Flag(key="d", default="on", off_variation="off")
    b = Flag(key="b", default="on", off_variation="off", prerequisites=(Prerequisite("d", "on"),))
    c = Flag(key="c", default="on", off_variation="off", prerequisites=(Prerequisite("d", "on"),))
    a = Flag(
        key="a",
        default="win",
        off_variation="off",
        prerequisites=(Prerequisite("b", "on"), Prerequisite("c", "on")),
    )
    engine = FlagEngine([a, b, c, d], [Environment("prod")])
    assert engine.evaluate("a", "prod") == EvalResult("win", "default")


# README.md: "eq: actual == value (type-strict for bool vs int: True != 1, False != 0)."
# README.md: "semver_gte: both actual and value are \"MAJOR.MINOR.PATCH\" dot-separated non-negative integer strings, compared numerically as tuples (e.g. \"1.10.0\" >= \"1.2.0\" is True). Malformed strings return False."
def test_condition_operators_type_strict_and_semver():
    flag = Flag(
        key="f",
        default="no",
        off_variation="off",
        rules=(
            Rule((Condition("flag", "eq", 1),), variation="int-one"),
            Rule((Condition("ver", "semver_gte", "1.2.0"), Condition("path", "prefix", "/api/")), variation="v2"),
            Rule((Condition("role", "in", ("admin", "staff")),), variation="staff"),
        ),
    )
    engine = FlagEngine([flag], [Environment("prod")])
    assert engine.evaluate("f", "prod", {"flag": True}) == EvalResult("no", "default")
    assert engine.evaluate("f", "prod", {"flag": 1}) == EvalResult("int-one", "rule_match")
    assert engine.evaluate("f", "prod", {"ver": "1.10.0", "path": "/api/v1"}) == EvalResult(
        "v2", "rule_match"
    )
    assert engine.evaluate("f", "prod", {"ver": "1.10.beta", "path": "/api/v1"}) == EvalResult(
        "no", "default"
    )
    assert engine.evaluate("f", "prod", {"role": "admin"}) == EvalResult("staff", "rule_match")
    assert engine.evaluate("f", "prod", {}) == EvalResult("no", "default")


# README.md: "If rule.rollout is set: check deterministic bucket against rule.rollout.percent. If it hits, return EvalResult(rule.rollout.variation, \"rule_rollout\"). If it misses (including missing/empty user_id), continue evaluating the remaining rules (do not stop)."
def test_rule_rollout_miss_continues_to_next_rule():
    hit_uid = _user_for_bucket("exp", "salt1", lambda b: b < 50)
    miss_uid = _user_for_bucket("exp", "salt1", lambda b: b >= 50)
    flag = Flag(
        key="exp",
        default="default",
        off_variation="off",
        salt="salt1",
        rules=(
            Rule((Condition("beta", "eq", True),), rollout=Rollout(50, "variant-a")),
            Rule((Condition("country", "eq", "KZ"),), variation="local"),
        ),
    )
    engine = FlagEngine([flag], [Environment("prod")])
    assert engine.evaluate("exp", "prod", {"beta": True, "country": "KZ", "user_id": hit_uid}) == EvalResult(
        "variant-a", "rule_rollout"
    )
    assert engine.evaluate("exp", "prod", {"beta": True, "country": "KZ", "user_id": miss_uid}) == EvalResult(
        "local", "rule_match"
    )
    assert engine.evaluate("exp", "prod", {"beta": True, "country": "KZ"}) == EvalResult(
        "local", "rule_match"
    )


# README.md: "Bucket is computed as: int(hashlib.sha256(f\"{flag.key}:{flag.salt}:{user_id}\".encode(\"utf-8\")).hexdigest()[:8], 16) % 100."
def test_rollout_bucket_depends_on_key_and_salt_and_missing_user_misses():
    flag1 = Flag(key="k1", default="d", off_variation="off", salt="s1", fallthrough_rollout=Rollout(100, "r"))
    flag2 = Flag(key="k2", default="d", off_variation="off", salt="s1", fallthrough_rollout=Rollout(0, "r"))
    engine = FlagEngine([flag1, flag2], [Environment("prod")])
    assert engine.evaluate("k1", "prod", {"user_id": ""}) == EvalResult("d", "default")
    assert engine.evaluate("k1", "prod", {}) == EvalResult("d", "default")
    assert engine.evaluate("k1", "prod", {"user_id": "abc"}) == EvalResult("r", "rollout")
    assert engine.evaluate("k2", "prod", {"user_id": "abc"}) == EvalResult("d", "default")
    assert rollout_bucket("k1", "s1", "alice") != rollout_bucket("k1", "s2", "alice") or rollout_bucket("k1", "s1", "bob") != rollout_bucket("k1", "s2", "bob")


# README.md: "Rollout(percent: int, variation: str) — percent must be an integer 0 <= percent <= 100 (ValueError otherwise)."
def test_rollout_validation():
    with pytest.raises(ValueError):
        Rollout(-1, "a")
    with pytest.raises(ValueError):
        Rollout(101, "a")
    with pytest.raises(ValueError):
        Rollout(True, "a")
