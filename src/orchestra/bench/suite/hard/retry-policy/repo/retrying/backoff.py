"""Delays between attempts (README.md, rule 3)."""

from __future__ import annotations

import random

from retrying.policy import RetryPolicy


def delay(policy: RetryPolicy, attempt: int) -> float:
    """Delay after failed attempt ``attempt`` (1-based)."""
    value = min(policy.max_delay, policy.base * policy.factor ** (attempt - 1))
    if policy.jitter:
        value = random.uniform(0, value)
    return value
