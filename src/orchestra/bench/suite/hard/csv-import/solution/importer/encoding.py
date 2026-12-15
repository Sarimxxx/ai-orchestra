"""Decoding files (README.md, "Files")."""

from __future__ import annotations

from pathlib import Path


def decode(data: bytes) -> tuple[str, str]:
    """Return the text and the name of the encoding that worked."""
    try:
        # utf-8-sig drops a byte order mark and is plain UTF-8 otherwise.
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1251"), "cp1251"


def read_text(path: str | Path) -> str:
    return decode(Path(path).read_bytes())[0]


def delimiter(text: str) -> str:
    header = text.split("\n", 1)[0]
    return ";" if ";" in header else ","
