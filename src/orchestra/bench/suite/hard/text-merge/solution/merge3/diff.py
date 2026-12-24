"""Line alignment helpers using difflib."""

from __future__ import annotations

import difflib


def match_base_indices(base: list[str], side: list[str]) -> dict[int, int]:
    """Map each unchanged base line index to its matching index in ``side``."""
    matcher = difflib.SequenceMatcher(None, base, side, autojunk=False)
    mapping: dict[int, int] = {}
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            mapping[block.a + offset] = block.b + offset
    return mapping
