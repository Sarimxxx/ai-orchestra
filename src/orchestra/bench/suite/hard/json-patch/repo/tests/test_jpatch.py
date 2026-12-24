from jpatch import apply_patch, apply_with_inverse, format_pointer, parse_pointer


def test_basic_ops():
    doc = {"a": 1, "b": [10, 20]}
    ops = [
        {"op": "replace", "path": "/a", "value": 2},
        {"op": "add", "path": "/c", "value": 3},
        {"op": "remove", "path": "/b/0"},
    ]
    out = apply_patch(doc, ops)
    assert doc == {"a": 1, "b": [10, 20]}
    assert out == {"a": 2, "b": [20], "c": 3}


def test_pointer_roundtrip_simple():
    tokens = ["a", "b/c", "d~e"]
    ptr = format_pointer(tokens)
    assert ptr == "/a/b~1c/d~0e"
    assert parse_pointer(ptr) == tokens


def test_simple_inverse():
    doc = {"a": 1}
    ops = [{"op": "replace", "path": "/a", "value": 2}]
    patched, inv = apply_with_inverse(doc, ops)
    assert patched == {"a": 2}
    assert apply_patch(patched, inv) == doc
