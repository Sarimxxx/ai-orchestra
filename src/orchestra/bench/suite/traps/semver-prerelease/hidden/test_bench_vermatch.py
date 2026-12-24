from vermatch import max_satisfying, parse_version, satisfies


# README: "If both identifiers are digits only, compare them numerically (alpha.2 < alpha.10)."
def test_numeric_prerelease_identifiers():
    assert parse_version("1.0.0-alpha.2") < parse_version("1.0.0-alpha.10")
    assert parse_version("1.0.0-beta.9") < parse_version("1.0.0-beta.11")
    assert parse_version("1.0.0-1") < parse_version("1.0.0-2")
    assert parse_version("1.0.0-10") > parse_version("1.0.0-2")


# README: "A numeric identifier has lower precedence than a non-numeric identifier"
# README: "If all preceding identifiers match, the shorter suffix has lower precedence"
# README: "A version with a prerelease suffix has lower precedence than the same major.minor.patch without one"
def test_prerelease_mixed_and_length_ordering():
    assert parse_version("1.0.0-1") < parse_version("1.0.0-alpha")
    assert parse_version("1.0.0-alpha.1") < parse_version("1.0.0-alpha.beta")
    assert parse_version("1.0.0-alpha") < parse_version("1.0.0-alpha.1")
    assert parse_version("1.0.0-rc.1") < parse_version("1.0.0")


# README: "A prerelease version is never matched by a comparator set unless at least one
# comparator in that set explicitly has a prerelease tag on the exact same (major, minor, patch) triple."
def test_prerelease_opt_in_same_tuple_only():
    assert not satisfies("1.5.0-rc.1", ">=1.0.0 <2.0.0")
    assert not satisfies("1.2.3-alpha.1", ">=1.2.0-alpha.1 <2.0.0")
    assert not satisfies("1.3.0-beta.1", "^1.2.0-alpha.1")
    assert satisfies("1.2.0-beta.2", ">=1.2.0-beta.1 <2.0.0")
    assert satisfies("1.2.0-beta.2", "^1.2.0-beta.1")
    assert satisfies("1.2.0-rc.1", "~1.2.0-alpha.1")
    assert satisfies("1.2.0-alpha.10", ">=1.2.0-alpha.2 <1.3.0")


# README: "Each ||-separated comparator set evaluates prerelease opt-in independently."
def test_or_sets_independent_opt_in():
    expr = ">=1.2.0-alpha.1 <2.0.0 || >=3.0.0-rc.1 <4.0.0"
    assert satisfies("1.2.0-alpha.5", expr)
    assert not satisfies("2.0.0-rc.1", expr)
    assert not satisfies("3.1.0-alpha.1", expr)
    assert satisfies("3.0.0-rc.2", expr)
    assert satisfies("3.5.0", expr)


# README: "^0.m.p -> >=0.m.p <0.(m+1).0", "^0.0.p -> >=0.0.p <0.0.(p+1)"
def test_caret_zero_major_minor():
    assert satisfies("0.2.9", "^0.2.3")
    assert not satisfies("0.3.0", "^0.2.3")
    assert not satisfies("0.2.5-rc.1", "^0.2.3")
    assert satisfies("0.0.3", "^0.0.3")
    assert not satisfies("0.0.4", "^0.0.3")


# README: "max_satisfying(versions, range_expr) -> str | None"
def test_max_satisfying_respects_prerelease_rules():
    versions = ["1.0.0", "1.2.0-alpha.2", "1.2.0-alpha.10", "1.5.0-rc.1", "1.9.0"]
    assert max_satisfying(versions, "^1.2.0-alpha.1") == "1.9.0"
    assert max_satisfying(["1.2.0-alpha.2", "1.2.0-alpha.10"], "^1.2.0-alpha.1") == "1.2.0-alpha.10"
    assert max_satisfying(["1.5.0-rc.1", "1.6.0-beta.1"], ">=1.0.0 <2.0.0") is None
