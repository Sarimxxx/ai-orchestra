"""Calling with retries (README.md, "Rules")."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from retrying import backoff
from retrying.errors import RetryError
from retrying.policy import RetryPolicy

T = TypeVar("T")


def _retryable(policy: RetryPolicy, exc: BaseException) -> bool:
    rule = policy.retry_on
    if isinstance(rule, tuple):
        return isinstance(exc, rule)
    return bool(rule(exc))


def _next_wait(policy: RetryPolicy, attempt: int, exc: BaseException, started: float) -> float:
    """How long to wait before the next attempt; raises ``RetryError`` to give up."""
    if attempt >= policy.max_attempts:
        raise RetryError(attempt) from exc
    wait = backoff.delay_for(policy, attempt, exc)
    if policy.deadline is not None and policy.clock.monotonic() + wait > started + policy.deadline:
        raise RetryError(attempt) from exc
    if policy.on_retry is not None:
        policy.on_retry(attempt, exc, wait)
    return wait


def call(policy: RetryPolicy, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    started = policy.clock.monotonic()
    attempt = 0
    while True:
        attempt += 1
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            if not _retryable(policy, exc):
                raise
            wait = _next_wait(policy, attempt, exc, started)
        policy.clock.sleep(wait)


async def acall(
    policy: RetryPolicy, fn: Callable[..., Awaitable[T]], *args: Any, **kwargs: Any
) -> T:
    started = policy.clock.monotonic()
    attempt = 0
    while True:
        attempt += 1
        try:
            return await fn(*args, **kwargs)
        except Exception as exc:
            if not _retryable(policy, exc):
                raise
            wait = _next_wait(policy, attempt, exc, started)
        await policy.clock.asleep(wait)
