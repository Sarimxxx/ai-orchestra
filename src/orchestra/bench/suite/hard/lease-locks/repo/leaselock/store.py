"""Lease state models and expiry helpers."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Lease:
    """An active lease grant on a resource."""

    resource: str
    owner: str
    fencing_token: int
    expires_at: float
    depth: int = 1


@dataclass(frozen=True)
class Waiter:
    """A queued waiter waiting for a resource lease."""

    owner: str
    ttl: float


def is_active(lease: Lease, now: float) -> bool:
    """Whether ``now <= lease.expires_at``."""
    return now <= lease.expires_at


class LockStore:
    """Stores active leases and FIFO wait queues per resource."""

    def __init__(self) -> None:
        self.leases: dict[str, Lease] = {}
        self.waiters: dict[str, deque[Waiter]] = {}
