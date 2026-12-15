"""Delays between attempts (README.md, rules 3 and 4)."""

from __future__ import annotations

from retrying.policy import RetryPolicy


def delay(policy: RetryPolicy, attempt: int) -> float:
    """Delay after failed attempt ``attempt`` (1-based)."""
    value = min(policy.max_delay, policy.base * policy.factor ** (attempt - 1))
    if policy.jitter:
        value = policy.rng.uniform(0, value)
    return value


def delay_for(policy: RetryPolicy, attempt: int, exc: BaseException) -> float:
    """``delay``, raised to the exception's ``retry_after`` if it has a number there."""
    value = delay(policy, attempt)
    after = getattr(exc, "retry_after", None)
    if isinstance(after, int | float) and not isinstance(after, bool):
        value = max(value, float(after))
    return value
