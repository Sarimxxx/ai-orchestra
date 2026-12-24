import pytest

from treesync import (
    CopyAction,
    DeleteAction,
    FileEntry,
    RenameAction,
    SyncConflictError,
    SyncPlan,
    apply_plan,
    build_plan,
)


# README.md: "dry_run=True must leave left, right, and base completely unchanged (no mutations of any dict) and must not raise on conflicts"
def test_dry_run_does_not_mutate_even_with_converged_and_conflicts():
    base = {"a": FileEntry(b"v1", 1), "c": FileEntry(b"old", 1)}
    left = {"a": FileEntry(b"v2", 2), "c": FileEntry(b"L", 2)}
    right = {"a": FileEntry(b"v2", 3), "c": FileEntry(b"R", 3)}
    l0, r0, b0 = dict(left), dict(right), dict(base)
    plan = build_plan(left, right, base)
    report = apply_plan(plan, left, right, base, dry_run=True)
    assert report.dry_run is True
    assert report.applied == ()
    assert report.skipped_conflicts == plan.conflicts
    assert left == l0 and right == r0 and base == b0


# README.md: "If skip_conflicts=False, raise SyncConflictError without mutating left, right, or base."
def test_conflict_raises_atomically_without_mutating_base():
    base = {"a": FileEntry(b"v1", 1), "b": FileEntry(b"x", 1)}
    left = {"a": FileEntry(b"v2", 2), "b": FileEntry(b"L", 2)}
    right = {"a": FileEntry(b"v2", 3), "b": FileEntry(b"R", 3)}
    l0, r0, b0 = dict(left), dict(right), dict(base)
    plan = build_plan(left, right, base)
    with pytest.raises(SyncConflictError):
        apply_plan(plan, left, right, base, skip_conflicts=False)
    assert left == l0 and right == r0 and base == b0


# README.md: "If multiple deletes or multiple creates share the same hash on that side, do not guess a rename; emit copy/delete actions instead."
def test_ambiguous_duplicate_hash_does_not_emit_rename():
    base = {"a": FileEntry(b"dup", 1), "b": FileEntry(b"dup", 1)}
    left = {"x": FileEntry(b"dup", 2), "y": FileEntry(b"dup", 2)}
    right = dict(base)
    plan = build_plan(left, right, base)
    assert not any(isinstance(a, RenameAction) for a in plan.actions)
    assert sum(isinstance(a, CopyAction) for a in plan.actions) == 2
    assert sum(isinstance(a, DeleteAction) for a in plan.actions) == 2


# README.md: "One side renames P -> Q while the other creates a different file at Q (kind="rename_collision", paths=sorted((P, Q)))."
def test_rename_collision_with_new_file_on_other_side():
    base = {"old.txt": FileEntry(b"orig", 1)}
    left = {"new.txt": FileEntry(b"orig", 2)}
    right = {"old.txt": FileEntry(b"orig", 1), "new.txt": FileEntry(b"other", 2)}
    plan = build_plan(left, right, base)
    assert len(plan.conflicts) == 1
    assert plan.conflicts[0].kind == "rename_collision"
    assert plan.conflicts[0].paths == ("new.txt", "old.txt")


# README.md: "One side renames P -> Q while the other modifies P (kind="rename_modify", paths=sorted((P, Q)))."
def test_rename_vs_modify_conflict():
    base = {"p": FileEntry(b"v1", 1)}
    left = {"q": FileEntry(b"v1", 2)}
    right = {"p": FileEntry(b"v2", 2)}
    plan = build_plan(left, right, base)
    assert len(plan.conflicts) == 1
    assert plan.conflicts[0].kind == "rename_modify"
    assert plan.conflicts[0].paths == ("p", "q")


# README.md: "left renames P -> Q, right renames P -> R with Q != R (kind="rename_rename", paths=sorted((P, Q, R)))."
def test_rename_vs_different_rename_conflict():
    base = {"p": FileEntry(b"same", 1)}
    left = {"q": FileEntry(b"same", 2)}
    right = {"r": FileEntry(b"same", 2)}
    plan = build_plan(left, right, base)
    assert len(plan.conflicts) == 1
    assert plan.conflicts[0].kind == "rename_rename"
    assert plan.conflicts[0].paths == ("p", "q", "r")


# README.md: "Applying rename actions on a side must handle swaps (a -> b, b -> a) and chains (a -> b, b -> c) without clobbering any file's content."
def test_swap_renames_do_not_clobber():
    base = {"a": FileEntry(b"alpha", 1), "b": FileEntry(b"beta", 1)}
    left = {"a": FileEntry(b"beta", 2), "b": FileEntry(b"alpha", 2)}
    right = dict(base)
    plan = SyncPlan(
        actions=(RenameAction("right", "a", "b"), RenameAction("right", "b", "a")),
        conflicts=(),
    )
    apply_plan(plan, left, right, base)
    assert right["a"].content == b"beta"
    assert right["b"].content == b"alpha"
    assert base["a"].content == b"beta"
    assert base["b"].content == b"alpha"


# README.md: "Applying rename actions on a side must handle swaps (a -> b, b -> a) and chains (a -> b, b -> c) without clobbering any file's content."
def test_chain_renames_do_not_clobber():
    base = {"a": FileEntry(b"one", 1), "b": FileEntry(b"two", 1)}
    left = {"b": FileEntry(b"one", 2), "c": FileEntry(b"two", 2)}
    right = dict(base)
    plan = SyncPlan(
        actions=(RenameAction("right", "a", "b"), RenameAction("right", "b", "c")),
        conflicts=(),
    )
    apply_plan(plan, left, right, base)
    assert "a" not in right
    assert right["b"].content == b"one"
    assert right["c"].content == b"two"


# README.md: "If skip_conflicts=True, apply only non-conflicting actions and never update base for any path involved in a skipped conflict (so a subsequent build_plan still surfaces that conflict)."
def test_skip_conflicts_preserves_base_and_conflict_reappears():
    base = {"ok": FileEntry(b"1", 1), "c": FileEntry(b"base", 1)}
    left = {"ok": FileEntry(b"2", 2), "c": FileEntry(b"L", 2)}
    right = {"ok": FileEntry(b"1", 1), "c": FileEntry(b"R", 2)}
    plan = build_plan(left, right, base)
    report = apply_plan(plan, left, right, base, skip_conflicts=True)
    assert right["ok"].content == b"2"
    assert base["c"].content == b"base"
    assert len(report.skipped_conflicts) == 1
    plan2 = build_plan(left, right, base)
    assert len(plan2.conflicts) == 1
    assert plan2.conflicts[0].paths == ("c",)


# README.md: "If both sides rename P -> Q identically (same target and same content), it converges cleanly with no conflict (base drops P and records Q)."
def test_identical_renames_on_both_sides_converge():
    base = {"p": FileEntry(b"data", 1)}
    left = {"q": FileEntry(b"data", 2)}
    right = {"q": FileEntry(b"data", 5)}
    plan = build_plan(left, right, base)
    assert not plan.conflicts
    apply_plan(plan, left, right, base)
    assert "p" not in base and base["q"].mtime == 5
