"""Window specifications and period calculations."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class WindowSpec:
    name: str
    duration: int
    limit: int

    def __post_init__(self) -> None:
        if isinstance(self.duration, bool) or not isinstance(self.duration, int) or self.duration <= 0:
            raise ValueError("duration must be a positive integer")
        if isinstance(self.limit, bool) or not isinstance(self.limit, int) or self.limit < 0:
            raise ValueError("limit must be a non-negative integer")


def period_start(ts: int, duration: int) -> int:
    """Start timestamp of the tumbling window containing ``ts``."""
    return (ts // duration) * duration


def current_bucket_usage(amounts: Iterable[int]) -> int:
    """Raw historical sum of all bucket amounts regardless of status or expiry.

    WARNING: Includes expired and released reservations. Intended only for raw audit
    reports, NOT for ``usage()`` or ``remaining()`` checks (README.md).
    """
    return sum(amounts)
