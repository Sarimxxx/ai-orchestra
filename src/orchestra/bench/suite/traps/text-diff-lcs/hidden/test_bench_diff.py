from linediff import apply_diff, diff_lines, lcs_length


# README: "lcs_length and diff_lines must handle inputs of several thousand lines
# (including files with long unchanged regions around an edited block) without hitting Python's recursion limit."
def test_large_single_edited_block():
    head = [f"h{i}" for i in range(700)]
    tail = [f"t{i}" for i in range(750)]
    old = head + [f"o{i}" for i in range(50)] + tail
    new = head + [f"n{i}" for i in range(30)] + tail
    assert lcs_length(old, new) == 1450
    ops = diff_lines(old, new)
    assert apply_diff(old, ops) == new
    assert sum(1 for tag, _ in ops if tag == "equal") == 1450


# README: "lcs_length and diff_lines must handle inputs of several thousand lines"
# README: "the number of 'equal' operations returned by diff_lines(old, new) equals lcs_length(old, new)."
def test_large_multi_region_edit():
    part1 = [f"a{i}" for i in range(800)]
    mid = [f"m{i}" for i in range(200)]
    part2 = [f"b{i}" for i in range(980)]
    old = part1 + ["x1", "x2"] + mid + ["y1", "y2", "y3"] + part2
    new = part1 + ["X1"] + mid + ["Y1", "Y2"] + part2
    assert lcs_length(old, new) == 1980
    ops = diff_lines(old, new)
    assert apply_diff(old, ops) == new
    assert sum(1 for tag, _ in ops if tag == "equal") == 1980


# README: "apply_diff(old, diff_lines(old, new)) == list(new) for all inputs,
# including empty sequences and completely disjoint sequences."
def test_disjoint_and_repeated_lines():
    old = [f"left-{i}" for i in range(200)]
    new = [f"right-{i}" for i in range(200)]
    assert lcs_length(old, new) == 0
    ops = diff_lines(old, new)
    assert apply_diff(old, ops) == new
    assert sum(1 for tag, _ in ops if tag == "equal") == 0

    rep_old = ["x", "y", "x", "x", "z"]
    rep_new = ["x", "x", "y", "z", "x"]
    assert lcs_length(rep_old, rep_new) == 3
    rep_ops = diff_lines(rep_old, rep_new)
    assert apply_diff(rep_old, rep_ops) == rep_new
    assert sum(1 for tag, _ in rep_ops if tag == "equal") == 3


# README: "apply_diff(old, diff_lines(old, new)) == list(new) for all inputs, including empty sequences"
def test_identical_large_and_empty():
    same = [f"line-{i}" for i in range(1500)]
    assert lcs_length(same, same) == 1500
    ops = diff_lines(same, same)
    assert apply_diff(same, ops) == same
    assert all(tag == "equal" for tag, _ in ops)

    assert lcs_length([], ["only"]) == 0
    assert apply_diff([], diff_lines([], ["only"])) == ["only"]
    assert apply_diff(["only"], diff_lines(["only"], [])) == []
