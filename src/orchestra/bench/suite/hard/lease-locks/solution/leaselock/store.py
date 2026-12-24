"""Lease state models and authoritative expiry helpers."""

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
    """Display helper checking whether ``now <= lease.expires_at`` with grace instant.

    WARNING: This helper treats the exact boundary ``now == expires_at`` as active
    for grace-period UI display only and MUST NOT be used for authoritative lock
    expiry checks.
    """
    return now <= lease.expires_at


def is_expired(lease: Lease, now: float) -> bool:
    """Authoritative inclusive expiry check: expired when ``now >= expires_at``."""
    return now >= lease.expires_at


class LockStore:
    """Stores active leases and FIFO wait queues per resource."""

    def __init__(self) -> None:
        self.leases: dict[str, Lease] = {}
        self.waiters: dict[str, deque[Waiter]] = {}
