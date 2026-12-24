from vermatch import max_satisfying, parse_version, satisfies


def test_basic_ordering_and_ranges():
    assert parse_version("1.2.3") > parse_version("1.2.2")
    assert parse_version("1.0.0-rc.1") < parse_version("1.0.0")
    assert satisfies("1.5.0", ">=1.0.0 <2.0.0")
    assert not satisfies("2.0.0", "^1.2.0")
    assert satisfies("1.2.9", "~1.2.3")
    assert satisfies("3.0.0", "^1.0.0 || >=3.0.0")
    assert max_satisfying(["1.0.0", "1.9.0", "2.0.0"], "^1.0.0") == "1.9.0"


def test_interval_excludes_prerelease():
    assert not satisfies("1.5.0-rc.1", ">=1.0.0 <2.0.0")
    assert not satisfies("1.3.0-beta.1", "^1.2.0")
