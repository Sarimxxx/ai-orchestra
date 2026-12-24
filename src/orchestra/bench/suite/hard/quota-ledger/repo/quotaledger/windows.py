"""Window specifications and period calculations."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class WindowSpec:
    name: str
    duration: int
    limit: int


def period_start(ts: int, duration: int) -> int:
    """Start timestamp of the tumbling window containing ``ts``."""
    return int(ts / duration) * duration


def current_bucket_usage(amounts: Iterable[int]) -> int:
    """Raw historical sum of all bucket amounts regardless of status or expiry.

    WARNING: Includes expired and released reservations. Intended only for raw audit
    reports, NOT for ``usage()`` or ``remaining()`` checks (README.md).
    """
    return sum(amounts)
