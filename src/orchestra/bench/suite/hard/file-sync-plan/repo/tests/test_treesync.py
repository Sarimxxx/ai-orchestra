from treesync import FileEntry, apply_plan, build_plan


def test_simple_copy_and_delete():
    base = {"a.txt": FileEntry(b"hello", 1), "old.txt": FileEntry(b"bye", 1)}
    left = {"a.txt": FileEntry(b"hello world", 2)}
    right = dict(base)
    plan = build_plan(left, right, base)
    assert not plan.conflicts
    apply_plan(plan, left, right, base)
    assert left == right
    assert "old.txt" not in right
    assert right["a.txt"].content == b"hello world"


def test_unique_rename_propagates():
    base = {"a.txt": FileEntry(b"data", 1)}
    left = {"b.txt": FileEntry(b"data", 2)}
    right = dict(base)
    plan = build_plan(left, right, base)
    assert not plan.conflicts
    apply_plan(plan, left, right, base)
    assert "a.txt" not in right and right["b.txt"].content == b"data"
