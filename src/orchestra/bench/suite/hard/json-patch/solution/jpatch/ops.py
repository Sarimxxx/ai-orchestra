"""Low-level JSON Patch operation helpers."""

from __future__ import annotations

import copy
from typing import Any

from jpatch.errors import (
    PatchConflictError,
    PatchError,
    PatchPointerError,
    PatchTestError,
)
from jpatch.pointer import parse_array_index, parse_pointer


def json_equal(a: Any, b: Any) -> bool:
    """Strict JSON equality: bool is distinct from int/float."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    return a == b


def _resolve_parent(doc: Any, tokens: list[str]) -> tuple[Any, str]:
    cur = doc
    for tok in tokens[:-1]:
        if isinstance(cur, dict):
            if tok not in cur:
                raise PatchPointerError(f"missing object key: {tok!r}")
            cur = cur[tok]
        elif isinstance(cur, list):
            if tok == "-":
                raise PatchPointerError("'-' cannot be used as an intermediate token")
            idx = parse_array_index(tok)
            if idx >= len(cur):
                raise PatchPointerError(f"array index out of range: {tok!r}")
            cur = cur[idx]
        else:
            raise PatchPointerError(f"cannot traverse into {type(cur).__name__}")
    return cur, tokens[-1]


def get_value(doc: Any, pointer: str) -> Any:
    tokens = parse_pointer(pointer)
    if not tokens:
        return doc
    parent, key = _resolve_parent(doc, tokens)
    if isinstance(parent, dict):
        if key not in parent:
            raise PatchPointerError(f"missing object key: {key!r}")
        return parent[key]
    if isinstance(parent, list):
        if key == "-":
            raise PatchPointerError("'-' is not valid for reading")
        idx = parse_array_index(key)
        if idx >= len(parent):
            raise PatchPointerError(f"array index out of range: {key!r}")
        return parent[idx]
    raise PatchPointerError(f"cannot read from {type(parent).__name__}")


def _is_proper_prefix(prefix: list[str], path: list[str]) -> bool:
    return len(prefix) < len(path) and path[: len(prefix)] == prefix


def apply_single_op(doc: Any, op: dict[str, Any]) -> Any:
    """Apply one RFC 6902 JSON Patch operation."""
    kind = op.get("op")
    path = op.get("path")
    if not isinstance(kind, str) or not isinstance(path, str):
        raise PatchError("operation requires string 'op' and 'path'")
    tokens = parse_pointer(path)

    if kind == "add":
        if "value" not in op:
            raise PatchError("add requires 'value'")
        value = copy.deepcopy(op["value"])
        if not tokens:
            return value
        parent, key = _resolve_parent(doc, tokens)
        if isinstance(parent, dict):
            parent[key] = value
        elif isinstance(parent, list):
            if key == "-":
                parent.append(value)
            else:
                idx = parse_array_index(key)
                if idx > len(parent):
                    raise PatchPointerError(f"array index out of range: {key!r}")
                parent.insert(idx, value)
        else:
            raise PatchPointerError(f"cannot add into {type(parent).__name__}")
        return doc

    if kind == "remove":
        if not tokens:
            raise PatchPointerError("cannot remove root")
        parent, key = _resolve_parent(doc, tokens)
        if isinstance(parent, dict):
            if key not in parent:
                raise PatchPointerError(f"missing object key: {key!r}")
            del parent[key]
        elif isinstance(parent, list):
            if key == "-":
                raise PatchPointerError("'-' is not valid for remove")
            idx = parse_array_index(key)
            if idx >= len(parent):
                raise PatchPointerError(f"array index out of range: {key!r}")
            parent.pop(idx)
        else:
            raise PatchPointerError(f"cannot remove from {type(parent).__name__}")
        return doc

    if kind == "replace":
        if "value" not in op:
            raise PatchError("replace requires 'value'")
        value = copy.deepcopy(op["value"])
        if not tokens:
            return value
        parent, key = _resolve_parent(doc, tokens)
        if isinstance(parent, dict):
            if key not in parent:
                raise PatchPointerError(f"missing object key: {key!r}")
            parent[key] = value
        elif isinstance(parent, list):
            if key == "-":
                raise PatchPointerError("'-' is not valid for replace")
            idx = parse_array_index(key)
            if idx >= len(parent):
                raise PatchPointerError(f"array index out of range: {key!r}")
            parent[idx] = value
        else:
            raise PatchPointerError(f"cannot replace in {type(parent).__name__}")
        return doc

    if kind == "move":
        frm = op.get("from")
        if not isinstance(frm, str):
            raise PatchError("move requires string 'from'")
        from_tokens = parse_pointer(frm)
        if _is_proper_prefix(from_tokens, tokens):
            raise PatchConflictError(f"cannot move {frm!r} into its own descendant {path!r}")
        val = get_value(doc, frm)
        if from_tokens == tokens:
            return doc
        doc = apply_single_op(doc, {"op": "remove", "path": frm})
        return apply_single_op(doc, {"op": "add", "path": path, "value": val})

    if kind == "copy":
        frm = op.get("from")
        if not isinstance(frm, str):
            raise PatchError("copy requires string 'from'")
        val = copy.deepcopy(get_value(doc, frm))
        return apply_single_op(doc, {"op": "add", "path": path, "value": val})

    if kind == "test":
        if "value" not in op:
            raise PatchError("test requires 'value'")
        actual = get_value(doc, path)
        if not json_equal(actual, op["value"]):
            raise PatchTestError(f"test failed at {path!r}")
        return doc

    raise PatchError(f"unknown op: {kind!r}")
