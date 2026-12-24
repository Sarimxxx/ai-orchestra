from flagship import Condition, Environment, EvalResult, Flag, FlagEngine, Rule


def test_basic_rule_and_default():
    flag = Flag(
        key="checkout",
        default="off",
        off_variation="off",
        rules=(Rule((Condition("plan", "eq", "pro"),), variation="on"),),
    )
    engine = FlagEngine([flag], [Environment("prod")])
    assert engine.evaluate("checkout", "prod", {"plan": "pro"}) == EvalResult("on", "rule_match")
    assert engine.evaluate("checkout", "prod", {"plan": "free"}) == EvalResult("off", "default")


def test_disabled_flag_returns_off_variation():
    flag = Flag(key="beta", default="on", off_variation="disabled", enabled=False)
    engine = FlagEngine([flag], [Environment("prod")])
    assert engine.evaluate("beta", "prod") == EvalResult("disabled", "disabled")
