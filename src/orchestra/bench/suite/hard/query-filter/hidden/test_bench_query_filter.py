import pytest

from qfilter import FilterSyntaxError, evaluate, matches, parse


# README.md: "Operator precedence (highest to lowest): () > comparisons/predicates > NOT > AND > OR."
def test_and_binds_tighter_than_or():
    # True OR (False AND False) -> True, NOT (True OR False) AND False -> False
    assert matches("a = 1 OR b = 2 AND c = 3", {"a": 1, "b": 0, "c": 0}) is True
    assert matches("(a = 1 OR b = 2) AND c = 3", {"a": 1, "b": 0, "c": 0}) is False


# README.md: "Keywords (AND, OR, NOT, IS, NULL, IN, TRUE, FALSE) are case-insensitive."
def test_keywords_are_case_insensitive_and_fields_sensitive():
    assert matches("a = 1 and not b = true", {"a": 1, "b": False}) is True
    assert matches("A = 1", {"a": 1}) is False


# README.md: "Escaped trailing backslash (\"a\\\\\") closes the string cleanly and evaluates to a\\."
def test_string_escapes_including_trailing_backslash():
    assert matches(r'path = "a\\"', {"path": "a\\"}) is True
    assert matches(r'msg = "hi \"bob\"\n\tend"', {"msg": 'hi "bob"\n\tend'}) is True
    with pytest.raises(FilterSyntaxError):
        parse(r'msg = "\q"')
    with pytest.raises(FilterSyntaxError):
        parse('msg = "unterminated')


# README.md: "NOT True -> False, NOT False -> True, NOT None -> None."
def test_three_valued_not_on_null():
    assert evaluate("NOT a = 5", {}) is None
    assert matches("NOT a = 5", {}) is False
    assert evaluate("NOT (a != 5)", {"a": None}) is None


# README.md: "AND: False AND anything -> False (including False AND None -> False)"
def test_three_valued_and_or_short_circuit():
    assert evaluate("a = 1 AND b = 2", {"a": 0}) is False
    assert evaluate("a = 1 AND b = 2", {"a": 1}) is None
    assert evaluate("a = 1 OR b = 2", {"a": 1}) is True
    assert evaluate("a = 1 OR b = 2", {"a": 0}) is None


# README.md: "5 IN (1, NULL) -> None (so NOT (5 IN (1, NULL)) -> None, and matches returns False)."
def test_in_list_three_valued_null_semantics():
    assert evaluate("x IN ()", {}) is False
    assert evaluate("x IN (5, NULL)", {"x": 5}) is True
    assert evaluate("x IN (1, NULL)", {"x": 5}) is None
    assert matches("NOT (x IN (1, NULL))", {"x": 5}) is False
    assert evaluate("x IN (1, 2)", {}) is None


# README.md: "bool is distinct from int/float (True = 1 is False, False = 0 is False, True != 1 is True)."
def test_strict_bool_vs_int_and_numeric_equality():
    assert evaluate("flag = 1", {"flag": True}) is False
    assert evaluate("flag != 1", {"flag": True}) is True
    assert evaluate("n = 1.0", {"n": 1}) is True


# README.md: "Ordered comparisons (<, <=, >, >=) between incompatible types (e.g. str vs int, bool vs int, str vs bool) yield None (UNKNOWN), never TypeError."
def test_incompatible_ordered_comparison_returns_none():
    assert evaluate("x < 10", {"x": "abc"}) is None
    assert evaluate("x >= 0", {"x": True}) is None
    assert matches("x < 10", {"x": "abc"}) is False


# README.md: "If any key is missing, the value is None, or an intermediate value is not a Mapping, the field resolves to NULL (None)."
def test_dotted_path_through_non_mapping_resolves_to_null():
    assert matches("user.name IS NULL", {"user": "not-a-dict"}) is True
    assert matches("user.name = \"ann\"", {"user": {"name": "ann"}}) is True
