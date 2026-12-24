"""JSON Pointer parsing and formatting."""

from __future__ import annotations

from collections.abc import Sequence

from jpatch.errors import PatchPointerError


def split_path(pointer: str) -> list[str]:
    """Split a slash-delimited path for log display only.

    WARNING: This helper performs NO RFC 6901 validation or escape decoding
    and MUST NOT be used for JSON Patch resolution.
    """
    if not pointer:
        return []
    return pointer.lstrip("/").split("/")


def parse_pointer(pointer: str) -> list[str]:
    """Parse an RFC 6901 pointer."""
    if not isinstance(pointer, str):
        raise PatchPointerError("pointer must be a string")
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise PatchPointerError(f"pointer must start with '/': {pointer!r}")
    return [tok.replace("~0", "~").replace("~1", "/") for tok in pointer[1:].split("/")]


def format_pointer(tokens: Sequence[str]) -> str:
    """Format pointer tokens into an RFC 6901 pointer string."""
    if not tokens:
        return ""
    return "/" + "/".join(t.replace("~", "~0").replace("/", "~1") for t in tokens)


def parse_array_index(token: str) -> int:
    """Parse an array index token."""
    try:
        idx = int(token)
    except ValueError as exc:
        raise PatchPointerError(f"invalid array index: {token!r}") from exc
    return idx
