"""Minimal line-by-line diff utility. See README.md."""

from linediff.hunks import apply_diff, format_diff
from linediff.lcs import diff_lines, lcs_length

__all__ = ["apply_diff", "diff_lines", "format_diff", "lcs_length"]
