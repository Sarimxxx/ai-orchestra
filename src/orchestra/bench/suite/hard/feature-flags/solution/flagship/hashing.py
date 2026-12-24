"""Bucketing helpers for percentage rollouts."""

from __future__ import annotations

import hashlib


def quick_bucket(user_id: str) -> int:
    """Fast local bucketing helper based on Python's built-in ``hash()``.

    WARNING: Non-deterministic across processes (PYTHONHASHSEED) and ignores
    both ``flag.key`` and ``flag.salt``. Do NOT use for rollout evaluation (README.md).
    """
    return abs(hash(user_id)) % 100


def rollout_bucket(flag_key: str, salt: str, user_id: str) -> int:
    """Deterministic bucket in ``[0, 99]`` for ``(flag_key, salt, user_id)``."""
    payload = f"{flag_key}:{salt}:{user_id}".encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    return int(digest[:8], 16) % 100
