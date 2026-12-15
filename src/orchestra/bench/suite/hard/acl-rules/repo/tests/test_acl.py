import pytest

from acl import Registry, Role, UnknownRole, allow, check, deny, matches_resource


def test_basic_allow_and_default_deny():
    registry = Registry([Role("reader", [allow("read", "docs/**")])])
    assert check(registry, ["reader"], "read", "docs/a.md")
    assert not check(registry, ["reader"], "write", "docs/a.md")
    assert not check(registry, [], "read", "docs/a.md")


def test_one_level_inheritance():
    registry = Registry(
        [
            Role("reader", [allow("read", "docs/**")]),
            Role("editor", [allow("write", "docs/**")], inherits=["reader"]),
        ]
    )
    assert check(registry, ["editor"], "read", "docs/x")
    assert check(registry, ["editor"], "write", "docs/x")


def test_unknown_role():
    with pytest.raises(UnknownRole):
        check(Registry(), ["ghost"], "read", "x")


def test_double_star():
    assert matches_resource("docs/**", "docs")
    assert matches_resource("docs/**", "docs/a/b")
    assert not matches_resource("docs/**", "documents")


def test_bad_rule():
    with pytest.raises(ValueError):
        allow("", "x")
    with pytest.raises(ValueError):
        Registry([Role("a"), Role("a")])
    assert deny("read", "x").effect == "deny"
