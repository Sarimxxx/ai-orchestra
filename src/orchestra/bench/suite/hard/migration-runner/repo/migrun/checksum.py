"""Migration SQL checksum helpers."""

from __future__ import annotations

import hashlib


def raw_sha256(sql: str) -> str:
    """SHA-256 hex digest of the SQL text as it is."""
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def canonical_checksum(sql: str) -> str:
    """Compute canonical checksum."""
    return raw_sha256(sql)
