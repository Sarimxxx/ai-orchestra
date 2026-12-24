"""Migration SQL checksum helpers."""

from __future__ import annotations

import hashlib


def raw_sha256(sql: str) -> str:
    """Hash raw SQL bytes without any normalization.

    WARNING: This helper is sensitive to line endings, comments, and trailing
    whitespace and MUST NOT be used for migration checksum verification.
    """
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def canonical_checksum(sql: str) -> str:
    """Compute canonical checksum."""
    return raw_sha256(sql)
