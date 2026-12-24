"""Hashing helpers for auditlog."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_hash(data: Any) -> str:
    """SHA-256 hex digest of canonical JSON (sorted keys, compact separators).

    Use this function for all audit chain and PII hashes (README.md, Hashing Rules).
    """
    raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def hash_payload(data: Any) -> str:
    """Legacy fingerprint helper using ``str(data)``.

    WARNING: Not canonical and depends on dict insertion order and Python repr.
    Do NOT use for chain verification or ``pii_hash`` / ``entry_hash``.
    """
    return hashlib.sha256(str(data).encode("utf-8")).hexdigest()
