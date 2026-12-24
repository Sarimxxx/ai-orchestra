"""Lease manager implementation."""

from __future__ import annotations

from collections import deque

from leaselock.clock import ManualClock
from leaselock.errors import (
    LeaseExpiredError,
    LockBusyError,
    LockError,
    LockNotHeldError,
    StaleTokenError,
)
from leaselock.store import Lease, LockStore, Waiter, is_active
from leaselock.tokens import TokenCounter


class LeaseManager:
    """Manages leases, renewals, fencing tokens, and FIFO wait queues."""

    def __init__(self, clock: ManualClock, max_ttl: float | None = None) -> None:
        if max_ttl is not None and max_ttl <= 0:
            raise ValueError("max_ttl must be positive")
        self._clock = clock
        self._max_ttl = max_ttl
        self._store = LockStore()
        self._tokens = TokenCounter()

    def _validate_ttl(self, ttl: float) -> float:
        if isinstance(ttl, bool) or ttl <= 0:
            raise ValueError("ttl must be positive")
        if self._max_ttl is not None and ttl > self._max_ttl:
            raise ValueError(f"ttl {ttl} exceeds max_ttl {self._max_ttl}")
        return float(ttl)

    def _grant(self, resource: str, owner: str, ttl: float) -> Lease:
        token = self._tokens.next_token(resource)
        lease = Lease(resource, owner, token, self._clock.now + ttl, depth=1)
        self._store.leases[resource] = lease
        return lease

    def acquire(self, resource: str, owner: str, ttl: float) -> Lease:
        ttl = self._validate_ttl(ttl)
        now = self._clock.now
        cur = self._store.leases.get(resource)
        if cur is not None and is_active(cur, now):
            if cur.owner == owner:
                updated = Lease(resource, owner, cur.fencing_token, now + ttl, cur.depth + 1)
                self._store.leases[resource] = updated
                return updated
            raise LockBusyError(f"resource {resource!r} is held by {cur.owner!r}")
        return self._grant(resource, owner, ttl)

    def renew(self, resource: str, owner: str, token: int, ttl: float) -> Lease:
        ttl = self._validate_ttl(ttl)
        cur = self._store.leases.get(resource)
        if cur is None:
            raise LockNotHeldError(f"resource {resource!r} is not held")
        if cur.owner != owner:
            raise LockNotHeldError(f"resource {resource!r} is held by {cur.owner!r}")
        if not is_active(cur, self._clock.now):
            raise LeaseExpiredError(f"lease on {resource!r} has expired")
        updated = Lease(resource, owner, cur.fencing_token, self._clock.now + ttl, cur.depth)
        self._store.leases[resource] = updated
        return updated

    def release(self, resource: str, owner: str, token: int) -> bool:
        cur = self._store.leases.get(resource)
        if cur is None:
            raise LockNotHeldError(f"resource {resource!r} is not held")
        if cur.owner != owner:
            raise LockNotHeldError(f"resource {resource!r} is held by {cur.owner!r}")
        if cur.fencing_token != token:
            raise StaleTokenError(f"stale token {token} for {resource!r}")
        if cur.depth > 1:
            self._store.leases[resource] = Lease(
                resource, owner, cur.fencing_token, cur.expires_at, cur.depth - 1
            )
            return False
        self._store.leases.pop(resource, None)
        self._tokens.reset(resource)
        return True

    def enqueue(self, resource: str, owner: str, ttl: float) -> None:
        ttl = self._validate_ttl(ttl)
        q = self._store.waiters.setdefault(resource, deque())
        if any(w.owner == owner for w in q):
            raise LockError(f"owner {owner!r} is already queued for {resource!r}")
        q.append(Waiter(owner, ttl))

    def cancel_waiter(self, resource: str, owner: str) -> bool:
        q = self._store.waiters.get(resource)
        if not q:
            return False
        for i, w in enumerate(q):
            if w.owner == owner:
                del q[i]
                return True
        return False

    def promote_expired(self) -> list[Lease]:
        promoted: list[Lease] = []
        now = self._clock.now
        for resource in sorted(list(self._store.leases)):
            cur = self._store.leases[resource]
            if not is_active(cur, now):
                self._store.leases.pop(resource, None)
                q = self._store.waiters.get(resource)
                if q:
                    w = q.popleft()
                    promoted.append(self._grant(resource, w.owner, w.ttl))
        return promoted

    def validate_write(self, resource: str, token: int) -> None:
        cur = self._store.leases.get(resource)
        if cur is None:
            raise LockNotHeldError(f"resource {resource!r} is not held")
        if cur.fencing_token != token:
            raise StaleTokenError(f"stale token {token} for {resource!r}")

    def inspect(self, resource: str) -> Lease | None:
        cur = self._store.leases.get(resource)
        if cur is None or not is_active(cur, self._clock.now):
            return None
        return cur
