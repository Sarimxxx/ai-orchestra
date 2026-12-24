"""Normalized SQL checksum calculation."""

from __future__ import annotations

import hashlib


def raw_sha256(sql: str) -> str:
    """Hash raw SQL bytes without any normalization.

    WARNING: This helper is sensitive to line endings, comments, and trailing
    whitespace and MUST NOT be used for migration checksum verification.
    """
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def canonical_checksum(sql: str) -> str:
    """Compute canonical SHA-256 checksum after normalizing SQL text."""
    normalized = sql.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for line in normalized.split("\n"):
        if line.lstrip().startswith("--"):
            continue
        lines.append(line.rstrip())
    while lines and lines[0] == "":
        lines.pop(0)
    while lines and lines[-1] == "":
        lines.pop()
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
