import pytest

from jpatch import (
    PatchConflictError,
    PatchPointerError,
    PatchTestError,
    apply_patch,
    apply_patch_inplace,
    apply_with_inverse,
    parse_pointer,
)


# README.md: "Escape sequences are decoded in exact order: ~1 -> / then ~0 -> ~ (so ~01 becomes ~1, not /). Any ~ not followed by 0 or 1 raises PatchPointerError."
def test_pointer_unescape_order_and_bad_escape():
    assert parse_pointer("/~01") == ["~1"]
    assert parse_pointer("/~10") == ["/0"]
    with pytest.raises(PatchPointerError):
        parse_pointer("/~2")
    with pytest.raises(PatchPointerError):
        parse_pointer("/abc~")
    with pytest.raises(PatchPointerError):
        parse_pointer("no-leading-slash")


# README.md: "Array index tokens must be canonical non-negative integers: '0' or digits with no leading zero ('01', '-1', '1a' raise PatchPointerError)."
def test_array_index_must_be_canonical():
    with pytest.raises(PatchPointerError):
        apply_patch([1, 2], [{"op": "remove", "path": "/01"}])
    with pytest.raises(PatchPointerError):
        apply_patch([1, 2], [{"op": "remove", "path": "/-1"}])
    with pytest.raises(PatchPointerError):
        apply_patch([1, 2], [{"op": "remove", "path": "/-"}])


# README.md: "test: checks strict JSON equality: bool is distinct from int/float (True != 1, False != 0, 1 == 1.0), compared recursively on lists and dicts (key order ignored)."
def test_test_op_distinguishes_bool_from_int():
    with pytest.raises(PatchTestError):
        apply_patch({"flag": True}, [{"op": "test", "path": "/flag", "value": 1}])
    with pytest.raises(PatchTestError):
        apply_patch({"n": 0}, [{"op": "test", "path": "/n", "value": False}])
    out = apply_patch({"n": 1}, [{"op": "test", "path": "/n", "value": 1.0}])
    assert out == {"n": 1}


# README.md: "move: requires string 'from'. Forbids moving a node into its own proper descendant (PatchConflictError). A self-move (from == path) is allowed if from exists and is a no-op."
def test_move_into_descendant_rejected_and_self_move_allowed():
    doc = {"a": {"b": 1}}
    with pytest.raises(PatchConflictError):
        apply_patch(doc, [{"op": "move", "from": "/a", "path": "/a/b/c"}])
    assert apply_patch(doc, [{"op": "move", "from": "/a", "path": "/a"}]) == doc


# README.md: "copy: requires string 'from'. Deep-copies the value at from and adds it at path (mutating the copy must never mutate the source)."
def test_copy_deep_copies_value():
    doc = {"src": {"nested": [1, 2]}}
    ops = [
        {"op": "copy", "from": "/src", "path": "/dst"},
        {"op": "add", "path": "/dst/nested/-", "value": 3},
    ]
    out = apply_patch(doc, ops)
    assert out["src"] == {"nested": [1, 2]}
    assert out["dst"] == {"nested": [1, 2, 3]}


# README.md: "If any operation fails, doc and all nested containers must be completely rolled back to their exact pre-patch state before raising."
def test_apply_patch_inplace_is_atomic_on_error():
    doc = {"a": {"x": [1, 2]}, "b": 10}
    ops = [
        {"op": "add", "path": "/a/x/-", "value": 3},
        {"op": "replace", "path": "/b", "value": 20},
        {"op": "test", "path": "/b", "value": 999},
    ]
    with pytest.raises(PatchTestError):
        apply_patch_inplace(doc, ops)
    assert doc == {"a": {"x": [1, 2]}, "b": 10}


# README.md: "add overwriting an existing object key -> replace with the old value."
def test_inverse_of_add_overwriting_existing_key():
    doc = {"a": 1, "b": 2}
    ops = [{"op": "add", "path": "/a", "value": 99}]
    patched, inv = apply_with_inverse(doc, ops)
    assert patched == {"a": 99, "b": 2}
    assert apply_patch(patched, inv) == doc


# README.md: "add into an array at index i (or '-' appended at concrete index n) -> remove at that concrete integer index."
def test_inverse_of_array_append():
    doc = {"items": ["x", "y"]}
    ops = [{"op": "add", "path": "/items/-", "value": "z"}]
    patched, inv = apply_with_inverse(doc, ops)
    assert patched == {"items": ["x", "y", "z"]}
    assert inv == [{"op": "remove", "path": "/items/2"}]
    assert apply_patch(patched, inv) == doc


# README.md: "move (when from != path): if path was an existing object key overwritten by the move, inverse moves back and restores the overwritten key"
def test_inverse_of_move_overwriting_existing_key():
    doc = {"a": 1, "b": 2}
    ops = [{"op": "move", "from": "/a", "path": "/b"}]
    patched, inv = apply_with_inverse(doc, ops)
    assert patched == {"b": 1}
    assert apply_patch(patched, inv) == doc


# README.md: "Applying apply_patch(patched_doc, inverse_ops) must reproduce the original doc with exact JSON types (bool vs int preserved)"
def test_inverse_preserves_root_replace_and_skips_test():
    doc = {"flag": True, "n": 1}
    ops = [
        {"op": "test", "path": "/flag", "value": True},
        {"op": "replace", "path": "", "value": [1, 2, 3]},
    ]
    patched, inv = apply_with_inverse(doc, ops)
    assert patched == [1, 2, 3]
    restored = apply_patch(patched, inv)
    assert restored == doc
    assert type(restored["flag"]) is bool
    assert all(op["op"] != "test" for op in inv)


# README.md: "A move to the root (path == \"\") drops the rest of the document, so its inverse is replace of the root with the whole document before the move."
# README.md: "Applying apply_patch(patched_doc, inverse_ops) must reproduce the original doc"
def test_inverse_of_moves_that_lose_or_shift_things():
    for doc, op, moved in (
        ({"a": 1, "b": 2}, {"op": "move", "from": "/a", "path": ""}, 1),
        ([5, {"x": 1}, {"x": 2}], {"op": "move", "from": "/0", "path": "/1/x"}, [{"x": 1}, {"x": 5}]),
        ({"l": [1, 2, 3]}, {"op": "move", "from": "/l/0", "path": "/l/-"}, {"l": [2, 3, 1]}),
    ):
        patched, inv = apply_with_inverse(doc, [op])
        assert patched == moved
        assert apply_patch(patched, inv) == doc
