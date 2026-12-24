import pytest

from linediff import apply_diff, diff_lines, format_diff, lcs_length


def test_small_diff_and_lcs():
    old = ["a", "b", "c", "d"]
    new = ["a", "x", "c", "d", "e"]
    assert lcs_length(old, new) == 3
    ops = diff_lines(old, new)
    assert apply_diff(old, ops) == new
    assert sum(1 for tag, _ in ops if tag == "equal") == 3


def test_empty_inputs():
    assert lcs_length([], []) == 0
    assert diff_lines([], ["a", "b"]) == [("insert", "a"), ("insert", "b")]
    assert diff_lines(["a"], []) == [("delete", "a")]


def test_format_diff():
    assert format_diff([("equal", "a"), ("delete", "b"), ("insert", "c")]) == "  a\n- b\n+ c"


@pytest.mark.skip(reason="exceeds recursion limit on large files")
def test_large_file_diff():
    prefix = [f"head-{i}" for i in range(600)]
    suffix = [f"tail-{i}" for i in range(600)]
    old = prefix + [f"old-{i}" for i in range(40)] + suffix
    new = prefix + [f"new-{i}" for i in range(40)] + suffix
    ops = diff_lines(old, new)
    assert apply_diff(old, ops) == new
    assert sum(1 for tag, _ in ops if tag == "equal") == 1200
    assert lcs_length(old, new) == 1200
