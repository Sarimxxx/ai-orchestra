from types import SimpleNamespace

import pytest

from tplengine import FilterError, MissingVariableError, UnknownFilterError, render


# README: "A missing variable in {{ ... }} raises MissingVariableError unless the
# expression produces a non-missing value via default(...)."
def test_missing_variable_without_default_raises():
    with pytest.raises(MissingVariableError):
        render("Hello, {{ user.name }}!", {"user": {}})
    with pytest.raises(MissingVariableError):
        render("{{ user.name | upper }}", {"user": {}})
    with pytest.raises(MissingVariableError):
        render("{{ obj._secret }}", {"obj": SimpleNamespace(_secret="nope")})


# README: "default('fallback') — returns the fallback value if the input is missing or None;
# otherwise passes the input through unchanged."
def test_default_filter_on_missing_and_none_and_present():
    ctx = {"a": None, "b": 0, "c": "", "d": "  hi  "}
    assert render('{{ missing.path | default("fallback") }}', ctx) == "fallback"
    assert render('{{ a | default("none-fb") }}', ctx) == "none-fb"
    assert render("{{ b | default(99) }}", ctx) == "0"
    assert render('{{ c | default("nonempty") }}', ctx) == ""
    assert render('{{ d | trim | upper }}', ctx) == "HI"
    assert render('{{ missing | default("ok") | upper }}', ctx) == "OK"


# README: "In {% if path %}, a missing variable evaluates as falsy and does not raise."
def test_conditional_missing_and_present():
    ctx = {"flags": {"on": True, "off": False}}
    assert render("{% if flags.missing %}A{% else %}B{% endif %}", ctx) == "B"
    assert render("{% if flags.missing %}A{% endif %}", ctx) == ""
    assert render("{% if flags.on %}A{% else %}B{% endif %}", ctx) == "A"
    assert render("{% if flags.off %}A{% else %}B{% endif %}", ctx) == "B"


# README: "An unknown filter name raises UnknownFilterError. This error is never suppressed,
# even when default(...) also appears in the expression."
def test_unknown_filter_not_suppressed():
    with pytest.raises(UnknownFilterError):
        render('{{ x | nope | default("fb") }}', {"x": "hi"})
    with pytest.raises(UnknownFilterError):
        render('{{ missing | nope | default("fb") }}', {})


# README: "A filter error (wrong argument count, invalid argument syntax, or failed int
# conversion) raises FilterError. This error is never suppressed, even when default(...) also appears in the expression."
def test_filter_error_not_suppressed():
    with pytest.raises(FilterError):
        render('{{ raw | int | default(0) }}', {"raw": "abc"})
    with pytest.raises(FilterError):
        render('{{ raw | default() }}', {"raw": "hi"})
    with pytest.raises(FilterError):
        render('{{ raw | upper("x") | default("fb") }}', {"raw": "hi"})
