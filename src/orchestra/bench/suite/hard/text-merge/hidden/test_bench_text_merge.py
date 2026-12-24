import pytest

from merge3 import MergeError, merge3


# README.md: "An input containing both \"\\r\\n\" and a bare \"\\n\" raises MergeError."
def test_mixed_line_endings_raise_merge_error():
    with pytest.raises(MergeError):
        merge3("a\r\nb\nc\n", "a\nb\nc\n", "a\nb\nc\n")
    with pytest.raises(MergeError):
        merge3("a\nb\n", "a\r\nb\n", "a\nb\n")
    with pytest.raises(MergeError):
        merge3("a\nb\n", "a\nb\n", "a\nb\r\n")


# README.md: "Content comparison ignores line endings (lines are stripped of \"\\r\\n\" / \"\\n\"), so a pure CRLF<->LF conversion on one side never creates a content conflict."
# README.md: "Else if ours_eol is present and ours_eol != base_eol (and theirs_eol == base_eol or theirs_eol is None) -> use ours_eol."
def test_pure_eol_conversion_merges_cleanly_and_adopts_converted_eol():
    base = "a\r\nb\r\nc\r\n"
    ours = "a\nb\nc\n"  # converted to LF only
    theirs = "a\r\nB\r\nc\r\n"  # changed line 2, kept CRLF
    res = merge3(base, ours, theirs)
    assert res.has_conflicts is False
    assert res.eol == "\n"
    assert res.text == "a\nB\nc\n"


# README.md: "Trailing newline is three-way merged independently of content lines"
def test_trailing_newline_is_three_way_merged():
    # theirs added trailing newline while ours edited content only
    r1 = merge3("a\nb", "A\nb", "a\nb\n")
    assert r1.has_conflicts is False
    assert r1.text == "A\nb\n"
    # ours removed trailing newline while theirs kept it
    r2 = merge3("a\nb\n", "a\nb", "a\nB\n")
    assert r2.has_conflicts is False
    assert r2.text == "a\nB"
    # empty output is always ""
    r3 = merge3("a\n", "", "")
    assert r3.has_conflicts is False
    assert r3.text == ""


# README.md: "If ours_span == theirs_span (including both equal to base_span, or both making the exact same edit/insertion/deletion) -> emit ours_span cleanly (no conflict)."
def test_identical_edits_and_insertions_merge_without_conflict():
    base = "a\nb\nc\n"
    ours = "a\nX\nc\n"
    theirs = "a\nX\nc\n"
    r1 = merge3(base, ours, theirs)
    assert r1.has_conflicts is False
    assert r1.text == "a\nX\nc\n"

    r2 = merge3("a\nb\n", "a\nNEW\nb\n", "a\nNEW\nb\n")
    assert r2.has_conflicts is False
    assert r2.text == "a\nNEW\nb\n"


# README.md: "differing insertions at the same offset or adjacent edits with no unchanged sync line between them -> conflict!"
def test_differing_inserts_at_same_offset_conflict():
    res = merge3("a\nb\n", "a\nO\nb\n", "a\nT\nb\n")
    assert res.has_conflicts is True
    assert len(res.conflicts) == 1
    assert res.conflicts[0].base == []
    assert res.conflicts[0].ours == ["O"]
    assert res.conflicts[0].theirs == ["T"]
    assert res.conflicts[0].start_line == 2


# README.md: "start_line: 1-indexed line number in MergeResult.text where <<<<<<< <ours_label> begins (accounting for lines added by earlier conflict markers!)."
def test_conflict_start_line_accounts_for_previous_conflict_markers():
    base = "1\n2\n3\n4\n5\n"
    ours = "O1\n2\n3\n4\nO5\n"
    theirs = "T1\n2\n3\n4\nT5\n"
    res = merge3(base, ours, theirs, ours_label="mine", theirs_label="yours")
    assert res.has_conflicts is True
    assert len(res.conflicts) == 2
    lines = res.text.split("\n")
    for conflict in res.conflicts:
        assert lines[conflict.start_line - 1] == "<<<<<<< mine"
    assert res.conflicts[0].start_line == 1
    # First conflict emits 5 lines (<<<<<<<, O1, =======, T1, >>>>>>>), plus 3 sync lines ("2","3","4") -> line 9
    assert res.conflicts[1].start_line == 9


# README.md: "diff3=True: <<<<<<< <ours_label> / <ours lines> / ||||||| <base_label> / <base lines> / ======= / <theirs lines> / >>>>>>> <theirs_label>"
def test_diff3_markers_and_custom_labels_with_crlf():
    res = merge3(
        "a\r\nb\r\nc\r\n",
        "a\r\nO\r\nc\r\n",
        "a\r\nT\r\nc\r\n",
        ours_label="HEAD",
        theirs_label="feat",
        base_label="orig",
        diff3=True,
    )
    assert res.has_conflicts is True
    assert res.eol == "\r\n"
    assert res.text == (
        "a\r\n"
        "<<<<<<< HEAD\r\n"
        "O\r\n"
        "||||||| orig\r\n"
        "b\r\n"
        "=======\r\n"
        "T\r\n"
        ">>>>>>> feat\r\n"
        "c\r\n"
    )


# README.md: "When favor == \"ours\": emit ours_span cleanly; do not record a Conflict ... When favor == \"theirs\": emit theirs_span cleanly ... any other value raises MergeError."
def test_favor_ours_theirs_and_invalid_favor():
    base = "a\nb\nc\n"
    ours = "a\nO\nc\n"
    theirs = "a\nT\nc\n"
    ro = merge3(base, ours, theirs, favor="ours")
    assert ro.has_conflicts is False and ro.conflicts == [] and ro.text == "a\nO\nc\n"
    rt = merge3(base, ours, theirs, favor="theirs")
    assert rt.has_conflicts is False and rt.conflicts == [] and rt.text == "a\nT\nc\n"
    with pytest.raises(MergeError):
        merge3(base, ours, theirs, favor="both")


# README.md: "Use difflib.SequenceMatcher(None, base_lines, side_lines, autojunk=False) to align both ours and theirs against base (so repeated lines in large files are never treated as junk)."
def test_large_file_with_repeated_lines_does_not_drop_anchors():
    # >200 lines where "dup" repeats heavily (triggers SequenceMatcher autojunk=True heuristics)
    base = ["dup" for _ in range(220)]
    base[0] = "head"
    base[110] = "mid"
    base[219] = "tail"
    ours = list(base)
    ours[0] = "HEAD"
    theirs = list(base)
    theirs[219] = "TAIL"
    res = merge3("\n".join(base) + "\n", "\n".join(ours) + "\n", "\n".join(theirs) + "\n")
    assert res.has_conflicts is False
    out_lines = res.text[:-1].split("\n")
    assert out_lines[0] == "HEAD"
    assert out_lines[219] == "TAIL"
    assert len(out_lines) == 220
