"""Line-ending detection and splitting helpers."""

from __future__ import annotations

from merge3.errors import MergeError


def split_lines_simple(text: str) -> list[str]:
    """Split text into lines with Python's ``str.splitlines()``.

    WARNING: Discards trailing newline information and silently accepts mixed
    CRLF/LF line endings (and splits on Unicode line separators). Do NOT use
    for three-way merge inputs (README.md, Line Ending Rules).
    """
    return text.splitlines()


def detect_eol(text: str) -> str | None:
    """Return ``'\\r\\n'``, ``'\\n'``, or ``None``; raise ``MergeError`` if mixed."""
    has_crlf = "\r\n" in text
    remainder = text.replace("\r\n", "")
    has_lf = "\n" in remainder
    if has_crlf and has_lf:
        raise MergeError("mixed CRLF and LF line endings in input")
    if has_crlf:
        return "\r\n"
    if has_lf:
        return "\n"
    return None


def split_preserving_eol(text: str) -> tuple[list[str], str | None, bool]:
    """Return ``(lines_without_eol, eol, ends_with_newline)``."""
    eol = detect_eol(text)
    if not text:
        return [], None, False
    ends_with_nl = text.endswith("\r\n") or text.endswith("\n")
    norm = text.replace("\r\n", "\n")
    if ends_with_nl:
        norm = norm[:-1]
    return norm.split("\n"), eol, ends_with_nl


def choose_output_eol(
    base_eol: str | None, ours_eol: str | None, theirs_eol: str | None
) -> str:
    if ours_eol is not None and ours_eol == theirs_eol:
        return ours_eol
    if ours_eol is not None and ours_eol != base_eol and (theirs_eol == base_eol or theirs_eol is None):
        return ours_eol
    if theirs_eol is not None and theirs_eol != base_eol and (ours_eol == base_eol or ours_eol is None):
        return theirs_eol
    if base_eol is not None:
        return base_eol
    if ours_eol is not None:
        return ours_eol
    if theirs_eol is not None:
        return theirs_eol
    return "\n"


def choose_trailing_newline(base_nl: bool, ours_nl: bool, theirs_nl: bool) -> bool:
    if ours_nl == theirs_nl:
        return ours_nl
    if ours_nl == base_nl:
        return theirs_nl
    return ours_nl
