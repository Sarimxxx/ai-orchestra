"""Exact inverse patch generation."""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from jpatch.errors import PatchError
from jpatch.ops import _resolve_parent, apply_single_op, get_value
from jpatch.pointer import format_pointer, parse_pointer


def _inverse_for_add(cur: Any, path: str) -> dict[str, Any]:
    tokens = parse_pointer(path)
    if not tokens:
        return {"op": "replace", "path": "", "value": copy.deepcopy(cur)}
    parent, key = _resolve_parent(cur, tokens)
    if isinstance(parent, dict):
        if key in parent:
            return {"op": "replace", "path": path, "value": copy.deepcopy(parent[key])}
        return {"op": "remove", "path": path}
    if isinstance(parent, list):
        if key == "-":
            concrete = format_pointer([*tokens[:-1], str(len(parent))])
            return {"op": "remove", "path": concrete}
        return {"op": "remove", "path": path}
    return {"op": "remove", "path": path}


def _inverse_for_move(cur: Any, frm: str, path: str) -> list[dict[str, Any]]:
    from_tokens = parse_pointer(frm)
    to_tokens = parse_pointer(path)
    if from_tokens == to_tokens:
        return []
    # Check whether destination overwrites an existing object key.
    overwritten: tuple[bool, Any] = (False, None)
    dest_concrete = path
    if to_tokens:
        try:
            dest_parent, dest_key = _resolve_parent(cur, to_tokens)
            if isinstance(dest_parent, dict) and dest_key in dest_parent:
                overwritten = (True, copy.deepcopy(dest_parent[dest_key]))
            elif isinstance(dest_parent, list) and dest_key == "-":
                same_list = (
                    len(from_tokens) == len(to_tokens)
                    and from_tokens[:-1] == to_tokens[:-1]
                )
                end_len = len(dest_parent) - 1 if same_list else len(dest_parent)
                dest_concrete = format_pointer([*to_tokens[:-1], str(end_len)])
        except Exception:
            pass
    inv = [{"op": "move", "from": dest_concrete, "path": frm}]
    if overwritten[0]:
        inv.append({"op": "add", "path": path, "value": overwritten[1]})
    return inv


def apply_with_inverse(
    doc: Any,
    ops: Sequence[Mapping[str, Any]],
) -> tuple[Any, list[dict[str, Any]]]:
    """Apply ``ops`` to a copy of ``doc`` and return ``(patched, inverse_ops)``."""
    cur = copy.deepcopy(doc)
    # Build per-step undo batches in forward order, then reverse batches.
    batches: list[list[dict[str, Any]]] = []

    for raw_op in ops:
        op = dict(raw_op)
        kind = op.get("op")
        path = op.get("path")
        if not isinstance(kind, str) or not isinstance(path, str):
            raise PatchError("operation requires string 'op' and 'path'")
        step_inv: list[dict[str, Any]] = []
        if kind == "add":
            step_inv = [_inverse_for_add(cur, path)]
        elif kind == "remove":
            old_val = copy.deepcopy(get_value(cur, path))
            step_inv = [{"op": "add", "path": path, "value": old_val}]
        elif kind == "replace":
            old_val = copy.deepcopy(get_value(cur, path))
            step_inv = [{"op": "replace", "path": path, "value": old_val}]
        elif kind == "move":
            frm = op.get("from")
            if not isinstance(frm, str):
                raise PatchError("move requires string 'from'")
            step_inv = _inverse_for_move(cur, frm, path)
        elif kind == "copy":
            step_inv = [_inverse_for_add(cur, path)]
        elif kind == "test":
            step_inv = []
        cur = apply_single_op(cur, op)
        if step_inv:
            batches.append(step_inv)

    inverse: list[dict[str, Any]] = []
    for batch in reversed(batches):
        inverse.extend(batch)
    return cur, inverse
