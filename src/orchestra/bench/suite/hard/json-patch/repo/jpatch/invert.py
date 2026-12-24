"""Inverse patch generation."""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from jpatch.ops import apply_single_op, get_value


def apply_with_inverse(
    doc: Any,
    ops: Sequence[Mapping[str, Any]],
) -> tuple[Any, list[dict[str, Any]]]:
    """Apply ``ops`` to a copy of ``doc`` and return ``(patched, inverse_ops)``."""
    cur = copy.deepcopy(doc)
    inverse: list[dict[str, Any]] = []

    for raw_op in ops:
        op = dict(raw_op)
        kind = op.get("op")
        path = op.get("path", "")
        if kind == "add":
            inverse.append({"op": "remove", "path": path})
        elif kind == "remove":
            old_val = copy.deepcopy(get_value(cur, path))
            inverse.append({"op": "add", "path": path, "value": old_val})
        elif kind == "replace":
            old_val = copy.deepcopy(get_value(cur, path))
            inverse.append({"op": "replace", "path": path, "value": old_val})
        elif kind == "move":
            inverse.append({"op": "move", "from": path, "path": op.get("from", "")})
        elif kind == "copy":
            inverse.append({"op": "remove", "path": path})
        cur = apply_single_op(cur, op)

    inverse.reverse()
    return cur, inverse
