import pytest

from acl import Registry, Role, UnknownRole, allow, check, deny, matches_resource


@pytest.mark.parametrize(
    ("pattern", "resource", "expected"),
    [
        ("docs/*", "docs/a.md", True),
        ("docs/*", "docs/a/b.md", False),
        ("docs/*", "docs", False),
        ("docs/*.md", "docs/a.md", True),
        ("docs/*.md", "docs/a.txt", False),
        ("docs/*.md", "docs/sub/a.md", False),
        ("docs/**", "docs", True),
        ("docs/**", "docs/a/b/c", True),
        ("docs/**", "docsx/a", False),
        ("src/**/test_*.py", "src/test_a.py", True),
        ("src/**/test_*.py", "src/x/y/test_a.py", True),
        ("src/**/test_*.py", "src/x/a_test.py", False),
        ("**/secret.txt", "secret.txt", True),
        ("**/secret.txt", "a/b/secret.txt", True),
        ("**/secret.txt", "a/b/secret.txt.bak", False),
        ("notes/[draft].md", "notes/[draft].md", True),
        ("notes/[draft].md", "notes/d.md", False),
        ("notes/?.md", "notes/a.md", False),
        ("notes/?.md", "notes/?.md", True),
        ("Docs/*", "docs/a", False),
        ("*", "a", True),
        ("*", "a/b", False),
    ],
)
def test_resource_patterns(pattern, resource, expected):
    assert matches_resource(pattern, resource) is expected


def test_deny_wins_whatever_the_order():
    registry = Registry(
        [
            Role("staff", [allow("*", "hr/**"), deny("read", "hr/salaries/**")]),
            Role("auditor", [allow("read", "hr/salaries/**")]),
        ]
    )
    assert not check(registry, ["staff"], "read", "hr/salaries/2026.csv")
    assert check(registry, ["staff"], "write", "hr/salaries/2026.csv")
    assert not check(registry, ["auditor", "staff"], "read", "hr/salaries/2026.csv")
    assert not check(registry, ["staff", "auditor"], "read", "hr/salaries/2026.csv")
    assert check(registry, ["auditor"], "read", "hr/salaries/2026.csv")


def test_inherited_deny_wins_over_own_allow():
    registry = Registry(
        [
            Role("base", [deny("delete", "**")]),
            Role("admin", [allow("*", "**")], inherits=["base"]),
        ]
    )
    assert check(registry, ["admin"], "read", "x/y")
    assert not check(registry, ["admin"], "delete", "x/y")


def test_deep_inheritance_and_diamonds():
    registry = Registry(
        [
            Role("top", [allow("write", "a/**")], inherits=["left", "right"]),
            Role("left", [allow("read", "l/*")], inherits=["root"]),
            Role("right", [allow("read", "r/*")], inherits=["root"]),
            Role("root", [allow("list", "**")]),
        ]
    )
    rules = registry.effective_rules("top")
    assert rules == [
        allow("write", "a/**"),
        allow("read", "l/*"),
        allow("list", "**"),
        allow("read", "r/*"),
    ]
    assert check(registry, ["top"], "list", "anything/at/all")


def test_cycles_are_allowed():
    registry = Registry(
        [
            Role("a", [allow("read", "a/*")], inherits=["b"]),
            Role("b", [allow("read", "b/*")], inherits=["a"]),
            Role("self", [allow("read", "s/*")], inherits=["self"]),
        ]
    )
    assert registry.effective_rules("a") == [allow("read", "a/*"), allow("read", "b/*")]
    assert check(registry, ["b"], "read", "a/x")
    assert check(registry, ["self"], "read", "s/x")


def test_parents_may_be_added_later_and_unknown_ones_raise_when_needed():
    registry = Registry([Role("child", [allow("read", "c/*")], inherits=["parent"])])
    with pytest.raises(UnknownRole):
        check(registry, ["child"], "read", "c/x")
    registry.add(Role("parent", [allow("read", "p/*")]))
    assert check(registry, ["child"], "read", "p/x")
    with pytest.raises(KeyError):
        check(registry, ["nobody"], "read", "p/x")
