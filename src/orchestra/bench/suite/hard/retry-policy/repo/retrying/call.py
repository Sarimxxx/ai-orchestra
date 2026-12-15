"""Calling with retries."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from retrying import backoff
from retrying.errors import RetryError
from retrying.policy import RetryPolicy

T = TypeVar("T")


def call(policy: RetryPolicy, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    attempt = 0
    while True:
        attempt += 1
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            if attempt >= policy.max_attempts:
                raise RetryError(attempt) from exc
            wait = backoff.delay(policy, attempt)
            if policy.on_retry is not None:
                policy.on_retry(attempt, exc, wait)
            policy.clock.sleep(wait)
