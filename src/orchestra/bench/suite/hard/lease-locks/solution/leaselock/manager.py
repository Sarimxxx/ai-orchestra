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
from leaselock.store import Lease, LockStore, Waiter, is_expired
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

    def _promote_resource(self, resource: str) -> Lease | None:
        q = self._store.waiters.get(resource)
        if not q:
            return None
        w = q.popleft()
        return self._grant(resource, w.owner, w.ttl)

    def _check_holder(self, resource: str, owner: str, token: int) -> Lease:
        cur = self._store.leases.get(resource)
        hw = self._tokens.high_water(resource)
        if cur is None:
            raise LockNotHeldError(f"resource {resource!r} is not held")
        if token < hw:
            raise StaleTokenError(f"stale token {token} for {resource!r}")
        if cur.owner != owner:
            if is_expired(cur, self._clock.now):
                raise LeaseExpiredError(f"lease on {resource!r} has expired")
            raise LockNotHeldError(f"resource {resource!r} is held by {cur.owner!r}")
        if is_expired(cur, self._clock.now):
            raise LeaseExpiredError(f"lease on {resource!r} has expired")
        if token != cur.fencing_token:
            raise StaleTokenError(f"stale token {token} for {resource!r}")
        return cur

    def acquire(self, resource: str, owner: str, ttl: float) -> Lease:
        ttl = self._validate_ttl(ttl)
        now = self._clock.now
        cur = self._store.leases.get(resource)
        if cur is not None and not is_expired(cur, now):
            if cur.owner == owner:
                new_exp = max(cur.expires_at, now + ttl)
                updated = Lease(resource, owner, cur.fencing_token, new_exp, cur.depth + 1)
                self._store.leases[resource] = updated
                return updated
            raise LockBusyError(f"resource {resource!r} is held by {cur.owner!r}")

        # Lock is absent or expired: clear expired lease first.
        if cur is not None:
            self._store.leases.pop(resource, None)

        q = self._store.waiters.get(resource)
        if q:
            if q[0].owner == owner:
                q.popleft()
                return self._grant(resource, owner, ttl)
            self._promote_resource(resource)
            raise LockBusyError(f"resource {resource!r} granted to queued waiter")

        return self._grant(resource, owner, ttl)

    def renew(self, resource: str, owner: str, token: int, ttl: float) -> Lease:
        ttl = self._validate_ttl(ttl)
        cur = self._check_holder(resource, owner, token)
        updated = Lease(resource, owner, cur.fencing_token, self._clock.now + ttl, cur.depth)
        self._store.leases[resource] = updated
        return updated

    def release(self, resource: str, owner: str, token: int) -> bool:
        cur = self._check_holder(resource, owner, token)
        if cur.depth > 1:
            self._store.leases[resource] = Lease(
                resource, owner, cur.fencing_token, cur.expires_at, cur.depth - 1
            )
            return False
        self._store.leases.pop(resource, None)
        self._promote_resource(resource)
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
            if is_expired(cur, now):
                self._store.leases.pop(resource, None)
                nxt = self._promote_resource(resource)
                if nxt is not None:
                    promoted.append(nxt)
        return promoted

    def validate_write(self, resource: str, token: int) -> None:
        hw = self._tokens.high_water(resource)
        if token < hw:
            raise StaleTokenError(f"stale token {token} for {resource!r}")
        cur = self._store.leases.get(resource)
        if cur is None:
            raise LockNotHeldError(f"resource {resource!r} is not held")
        if is_expired(cur, self._clock.now):
            raise LeaseExpiredError(f"lease on {resource!r} has expired")
        if token != cur.fencing_token:
            raise StaleTokenError(f"stale token {token} for {resource!r}")

    def inspect(self, resource: str) -> Lease | None:
        cur = self._store.leases.get(resource)
        if cur is None:
            return self._promote_resource(resource)
        if is_expired(cur, self._clock.now):
            nxt = self._promote_resource(resource)
            if nxt is not None:
                return nxt
            return None
        return cur
