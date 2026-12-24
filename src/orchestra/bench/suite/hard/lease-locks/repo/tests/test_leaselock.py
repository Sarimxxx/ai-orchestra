import pytest

from leaselock import LeaseManager, LockBusyError, ManualClock


def test_acquire_and_release():
    clock = ManualClock(0.0)
    mgr = LeaseManager(clock)
    lease = mgr.acquire("db", "w1", ttl=10.0)
    assert lease.owner == "w1"
    assert lease.fencing_token == 1
    assert mgr.release("db", "w1", lease.fencing_token) is True
    assert mgr.inspect("db") is None


def test_busy_lock_rejects_other_owner():
    clock = ManualClock(0.0)
    mgr = LeaseManager(clock)
    mgr.acquire("db", "w1", ttl=10.0)
    with pytest.raises(LockBusyError):
        mgr.acquire("db", "w2", ttl=10.0)
