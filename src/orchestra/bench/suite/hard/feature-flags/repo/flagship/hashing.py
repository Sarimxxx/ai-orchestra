"""Bucketing helpers for percentage rollouts."""

from __future__ import annotations

import hashlib


def quick_bucket(user_id: str) -> int:
    """Bucket ``0..99`` of a user, from Python's built-in ``hash()``."""
    return abs(hash(user_id)) % 100


def rollout_bucket(flag_key: str, salt: str, user_id: str) -> int:
    """Deterministic bucket in ``[0, 99]`` for ``(flag_key, salt, user_id)``."""
    digest = hashlib.sha256(f"{flag_key}:{user_id}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 100
