from merge3 import merge3


def test_clean_non_overlapping_merge():
    base = "a\nb\nc\nd"
    ours = "A\nb\nc\nd"
    theirs = "a\nb\nc\nD"
    res = merge3(base, ours, theirs)
    assert res.has_conflicts is False
    assert res.text == "A\nb\nc\nD"
    assert res.conflicts == []
