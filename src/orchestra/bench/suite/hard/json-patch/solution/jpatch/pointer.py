"""RFC 6901 JSON Pointer parsing and formatting."""

from __future__ import annotations

import re
from collections.abc import Sequence

from jpatch.errors import PatchPointerError

_BAD_ESCAPE = re.compile(r"~(?![01])")
_CANONICAL_INDEX = re.compile(r"^(?:0|[1-9][0-9]*)$")


def split_path(pointer: str) -> list[str]:
    """Split a slash-delimited path for log display only.

    WARNING: This helper performs NO RFC 6901 validation or escape decoding
    and MUST NOT be used for JSON Patch resolution.
    """
    if not pointer:
        return []
    return pointer.lstrip("/").split("/")


def parse_pointer(pointer: str) -> list[str]:
    """Parse and validate an RFC 6901 JSON Pointer."""
    if not isinstance(pointer, str):
        raise PatchPointerError("pointer must be a string")
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise PatchPointerError(f"pointer must start with '/': {pointer!r}")
    tokens: list[str] = []
    for raw in pointer[1:].split("/"):
        if _BAD_ESCAPE.search(raw):
            raise PatchPointerError(f"invalid escape sequence in pointer: {pointer!r}")
        tokens.append(raw.replace("~1", "/").replace("~0", "~"))
    return tokens


def format_pointer(tokens: Sequence[str]) -> str:
    """Format pointer tokens into an RFC 6901 pointer string."""
    if not tokens:
        return ""
    return "/" + "/".join(t.replace("~", "~0").replace("/", "~1") for t in tokens)


def parse_array_index(token: str) -> int:
    """Parse a canonical non-negative RFC 6901 array index."""
    if not _CANONICAL_INDEX.fullmatch(token):
        raise PatchPointerError(f"invalid array index: {token!r}")
    return int(token)
