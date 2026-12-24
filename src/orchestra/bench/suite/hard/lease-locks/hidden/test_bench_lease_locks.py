import pytest

from leaselock import (
    LeaseExpiredError,
    LeaseManager,
    LockBusyError,
    LockNotHeldError,
    ManualClock,
    StaleTokenError,
)


# README.md: "A lease is expired when clock.now >= lease.expires_at. At the exact instant clock.now == expires_at, the lease is no longer active."
def test_exact_expiry_boundary_is_expired():
    clock = ManualClock(0.0)
    mgr = LeaseManager(clock)
    lease = mgr.acquire("r", "w1", ttl=10.0)
    clock.advance(10.0)
    assert mgr.inspect("r") is None
    with pytest.raises(LeaseExpiredError):
        mgr.renew("r", "w1", lease.fencing_token, ttl=10.0)
    with pytest.raises(LeaseExpiredError):
        mgr.validate_write("r", lease.fencing_token)


# README.md: "Every new lease grant (including after release, expiry, or waiter promotion) increments the counter. Tokens never reset or go backwards."
def test_fencing_tokens_are_monotonic_across_release_and_expiry():
    clock = ManualClock(0.0)
    mgr = LeaseManager(clock)
    l1 = mgr.acquire("r", "w1", ttl=5.0)
    mgr.release("r", "w1", l1.fencing_token)
    l2 = mgr.acquire("r", "w2", ttl=5.0)
    assert l2.fencing_token > l1.fencing_token
    clock.advance(5.0)
    l3 = mgr.acquire("r", "w1", ttl=5.0)
    assert l3.fencing_token > l2.fencing_token
    with pytest.raises(StaleTokenError):
        mgr.validate_write("r", l1.fencing_token)


# README.md: "If owner holds an active (non-expired) lease on resource and calls acquire(resource, owner, ttl), depth increments by 1, fencing_token stays the same, and expires_at becomes max(lease.expires_at, clock.now + ttl) (re-entry never shortens the lease)."
def test_reentry_keeps_token_and_never_shrinks_expiry():
    clock = ManualClock(0.0)
    mgr = LeaseManager(clock)
    l1 = mgr.acquire("r", "w1", ttl=20.0)
    clock.advance(2.0)
    l2 = mgr.acquire("r", "w1", ttl=5.0)  # 2 + 5 = 7 < 20
    assert l2.depth == 2
    assert l2.fencing_token == l1.fencing_token
    assert l2.expires_at == 20.0
    assert mgr.release("r", "w1", l2.fencing_token) is False
    assert mgr.inspect("r").depth == 1
    assert mgr.release("r", "w1", l1.fencing_token) is True
    assert mgr.inspect("r") is None


# README.md: "If a lease exists and token < high_water_token, raise StaleTokenError (even if owner matches the current holder)."
def test_stale_token_from_same_owner_raises_stale_token_error():
    clock = ManualClock(0.0)
    mgr = LeaseManager(clock)
    old = mgr.acquire("r", "w1", ttl=5.0)
    clock.advance(5.0)
    new = mgr.acquire("r", "w1", ttl=10.0)
    assert new.fencing_token > old.fencing_token
    with pytest.raises(StaleTokenError):
        mgr.renew("r", "w1", old.fencing_token, ttl=10.0)
    with pytest.raises(StaleTokenError):
        mgr.release("r", "w1", old.fencing_token)


# README.md: "If owner's previous lease has expired (clock.now >= expires_at), calling acquire treats the lock as free: any queued waiter is promoted first (raising LockBusyError if another waiter is ahead), otherwise owner receives a fresh lease with depth=1 and a new fencing token."
def test_reacquire_after_expiry_grants_fresh_depth_and_token():
    clock = ManualClock(0.0)
    mgr = LeaseManager(clock)
    l1 = mgr.acquire("r", "w1", ttl=5.0)
    mgr.acquire("r", "w1", ttl=5.0)
    clock.advance(5.0)
    l2 = mgr.acquire("r", "w1", ttl=10.0)
    assert l2.depth == 1
    assert l2.fencing_token == l1.fencing_token + 1


# README.md: "A non-waiter calling acquire when waiters are queued (and the lock is free or expired) cannot barge ahead: the earliest waiter is promoted instead and acquire raises LockBusyError."
def test_fifo_waiter_prevents_barging_and_promotes_on_expiry():
    clock = ManualClock(0.0)
    mgr = LeaseManager(clock)
    mgr.acquire("r", "w1", ttl=5.0)
    mgr.enqueue("r", "w2", ttl=10.0)
    mgr.enqueue("r", "w3", ttl=10.0)
    clock.advance(5.0)
    with pytest.raises(LockBusyError):
        mgr.acquire("r", "intruder", ttl=10.0)
    cur = mgr.inspect("r")
    assert cur is not None and cur.owner == "w2"
    assert cur.expires_at == 15.0


# README.md: "If depth == 0, removes the lease, promotes the earliest FIFO waiter (if any), and returns True."
def test_release_promotes_earliest_waiter():
    clock = ManualClock(0.0)
    mgr = LeaseManager(clock)
    l1 = mgr.acquire("r", "w1", ttl=10.0)
    mgr.enqueue("r", "w2", ttl=7.0)
    mgr.enqueue("r", "w3", ttl=7.0)
    clock.advance(3.0)
    assert mgr.release("r", "w1", l1.fencing_token) is True
    cur = mgr.inspect("r")
    assert cur is not None and cur.owner == "w2"
    assert cur.fencing_token == 2
    assert cur.expires_at == 10.0


# README.md: "promote_expired() ... inspect(resource) promotes expired locks first and returns the active Lease or None."
def test_validate_write_and_promote_expired():
    clock = ManualClock(0.0)
    mgr = LeaseManager(clock)
    with pytest.raises(LockNotHeldError):
        mgr.validate_write("r", 1)
    l1 = mgr.acquire("r", "w1", ttl=5.0)
    mgr.validate_write("r", l1.fencing_token)
    mgr.enqueue("r", "w2", ttl=5.0)
    clock.advance(6.0)
    promoted = mgr.promote_expired()
    assert len(promoted) == 1 and promoted[0].owner == "w2"
    with pytest.raises(StaleTokenError):
        mgr.validate_write("r", l1.fencing_token)
    mgr.validate_write("r", promoted[0].fencing_token)
