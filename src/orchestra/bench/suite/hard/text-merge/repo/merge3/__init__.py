"""Deterministic three-way line-based text merge. See README.md."""

from merge3.errors import MergeError
from merge3.merger import Conflict, MergeResult, merge3
from merge3.newlines import detect_eol, split_lines_simple, split_preserving_eol

__all__ = [
    "Conflict",
    "MergeError",
    "MergeResult",
    "detect_eol",
    "merge3",
    "split_lines_simple",
    "split_preserving_eol",
]
