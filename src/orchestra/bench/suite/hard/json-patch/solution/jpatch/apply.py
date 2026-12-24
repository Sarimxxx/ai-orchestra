"""Patch application entry points with atomic in-place semantics."""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from jpatch.ops import apply_single_op


def apply_patch(doc: Any, ops: Sequence[Mapping[str, Any]]) -> Any:
    """Apply ``ops`` to a deep copy of ``doc`` without mutating the input."""
    result = copy.deepcopy(doc)
    for op in ops:
        result = apply_single_op(result, dict(op))
    return result


def apply_patch_inplace(doc: Any, ops: Sequence[Mapping[str, Any]]) -> Any:
    """Apply ``ops`` to ``doc`` atomically; on error ``doc`` is completely unchanged."""
    backup = copy.deepcopy(doc)
    result = doc
    try:
        for op in ops:
            result = apply_single_op(result, dict(op))
        return result
    except Exception:
        if isinstance(doc, dict) and isinstance(backup, dict):
            doc.clear()
            doc.update(backup)
        elif isinstance(doc, list) and isinstance(backup, list):
            doc[:] = backup
        raise
