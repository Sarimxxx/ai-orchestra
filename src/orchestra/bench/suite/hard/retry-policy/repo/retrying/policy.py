"""Retry policy settings."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field

from retrying.clock import Clock, RealClock

RetryOn = tuple[type[BaseException], ...] | Callable[[BaseException], bool]
OnRetry = Callable[[int, BaseException, float], None]


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base: float = 0.1
    factor: float = 2.0
    max_delay: float = 10.0
    jitter: bool = False
    retry_on: RetryOn = (Exception,)
    deadline: float | None = None
    on_retry: OnRetry | None = None
    rng: random.Random = field(default_factory=random.Random)
    clock: Clock = field(default_factory=RealClock)

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.base < 0 or self.factor < 1 or self.max_delay < 0:
            raise ValueError("delays must be non-negative and factor at least 1")
