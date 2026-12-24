import pytest

from quotaledger import (
    ManualClock,
    QuotaExceeded,
    QuotaLedger,
    ReservationError,
    WindowSpec,
)


# README.md: "When commit(res_id, actual) runs later (even after a shorter window rolled over to a new period while a longer window has not!), the committed usage is recorded in the period containing res.created_at, never in the period containing clock.now()."
def test_commit_after_short_window_rollover_charges_created_at_period():
    clock = ManualClock(50)
    ledger = QuotaLedger(clock, [WindowSpec("min", 60, 100), WindowSpec("hour", 3600, 150)])
    res = ledger.reserve("t1", 60, ttl=30)
    assert ledger.remaining("t1", "min") == 40
    assert ledger.remaining("t1", "hour") == 90

    # Advance past minute rollover (60), still before expiry (80) and hour rollover (3600)
    clock.advance(20)  # now = 70
    assert ledger.remaining("t1", "min") == 100
    assert ledger.remaining("t1", "hour") == 90

    committed = ledger.commit(res.id, 25)
    assert committed.status == "committed"
    assert committed.committed == 25
    # New minute window must NOT be charged
    assert ledger.usage("t1", "min") == 0
    assert ledger.remaining("t1", "min") == 100
    # Long window reflects committed 25 and freed 35
    assert ledger.usage("t1", "hour") == 25
    assert ledger.remaining("t1", "hour") == 125


# README.md: "Expired reservations automatically stop counting toward remaining() and future reserve() calls (without needing an explicit release()). Calling commit() or release() on an expired reservation sets its status to \"expired\" and raises ReservationError."
def test_expired_reservation_frees_quota_and_rejects_commit_or_release():
    clock = ManualClock(0)
    ledger = QuotaLedger(clock, [WindowSpec("min", 60, 100)])
    r1 = ledger.reserve("t1", 80, ttl=10)
    assert ledger.remaining("t1", "min") == 20
    with pytest.raises(QuotaExceeded) as info:
        ledger.reserve("t1", 30, ttl=10)
    assert info.value.window_name == "min"

    clock.advance(10)  # exact expiry boundary: now == expires_at
    assert ledger.remaining("t1", "min") == 100
    assert ledger.get(r1.id).status == "expired"
    r2 = ledger.reserve("t1", 90, ttl=20)
    assert r2.status == "reserved"
    assert ledger.remaining("t1", "min") == 10

    with pytest.raises(ReservationError):
        ledger.commit(r1.id, 10)
    with pytest.raises(ReservationError):
        ledger.release(r1.id)
    assert ledger.get(r1.id).status == "expired"


# README.md: "reserve() checks every window in specification order. If any window lacks enough remaining, raise QuotaExceeded(window_name=spec.name) without creating a reservation, charging any window, or recording the idempotency key."
def test_atomic_multi_window_check_and_failed_idempotency_retry():
    clock = ManualClock(0)
    ledger = QuotaLedger(clock, [WindowSpec("short", 60, 100), WindowSpec("long", 3600, 50)])
    first = ledger.reserve("t1", 30, ttl=10)
    with pytest.raises(QuotaExceeded) as info:
        ledger.reserve("t1", 40, ttl=20, idempotency_key="req-1")
    assert info.value.window_name == "long"
    # short window must remain untouched at 70
    assert ledger.remaining("t1", "short") == 70
    assert ledger.remaining("t1", "long") == 20

    # Release first hold -> retry with same idempotency_key MUST succeed
    ledger.release(first.id)
    retried = ledger.reserve("t1", 40, ttl=20, idempotency_key="req-1")
    assert retried.status == "reserved"
    assert ledger.remaining("t1", "long") == 10


# README.md: "idempotency_key is scoped per tenant: (tenant, idempotency_key). ... Repeating reserve(tenant, amount, idempotency_key=key) with the same amount returns the existing Reservation (with its current status ...) without deducting quota again."
def test_idempotency_key_scoped_per_tenant_and_amount_mismatch():
    clock = ManualClock(0)
    ledger = QuotaLedger(clock, [WindowSpec("w", 60, 100)])
    a1 = ledger.reserve("tenant-a", 40, idempotency_key="k1")
    a2 = ledger.reserve("tenant-a", 40, idempotency_key="k1")
    assert a1.id == a2.id
    assert ledger.remaining("tenant-a", "w") == 60

    b1 = ledger.reserve("tenant-b", 40, idempotency_key="k1")
    assert b1.id != a1.id
    assert ledger.remaining("tenant-b", "w") == 60

    with pytest.raises(ReservationError):
        ledger.reserve("tenant-a", 50, idempotency_key="k1")

    ledger.commit(a1.id, 15)
    a3 = ledger.reserve("tenant-a", 40, idempotency_key="k1")
    assert a3.id == a1.id and a3.status == "committed" and a3.committed == 15
    assert ledger.remaining("tenant-a", "w") == 85


# README.md: "Requires integer 0 <= actual <= res.amount (not bool); otherwise raise ReservationError leaving the reservation active (\"reserved\")."
def test_invalid_commit_amount_keeps_reservation_active():
    clock = ManualClock(0)
    ledger = QuotaLedger(clock, [WindowSpec("w", 60, 100)])
    res = ledger.reserve("t1", 40)
    for bad in (-1, 41, True, 1.5):
        with pytest.raises(ReservationError):
            ledger.commit(res.id, bad)
        assert ledger.get(res.id).status == "reserved"
        assert ledger.remaining("t1", "w") == 60
    ledger.commit(res.id, 0)
    assert ledger.usage("t1", "w") == 0
    assert ledger.remaining("t1", "w") == 100


# README.md: "committing or releasing a reservation whose status is already \"committed\", \"released\", or \"expired\" raises ReservationError."
def test_double_finalization_rejected():
    clock = ManualClock(0)
    ledger = QuotaLedger(clock, [WindowSpec("w", 60, 100)])
    r1 = ledger.reserve("t1", 20)
    ledger.commit(r1.id, 10)
    with pytest.raises(ReservationError):
        ledger.commit(r1.id, 10)
    with pytest.raises(ReservationError):
        ledger.release(r1.id)

    r2 = ledger.reserve("t1", 20)
    ledger.release(r2.id)
    with pytest.raises(ReservationError):
        ledger.release(r2.id)
    with pytest.raises(ReservationError):
        ledger.commit(r2.id, 5)


# README.md: "amount must be an integer > 0 (not bool), and ttl must be an integer > 0 (not bool); else raise ReservationError."
def test_invalid_reserve_arguments_do_not_record_key():
    clock = ManualClock(0)
    ledger = QuotaLedger(clock, [WindowSpec("w", 60, 100)])
    for bad_amt, bad_ttl in [(0, 10), (-5, 10), (True, 10), (10, 0), (10, -1)]:
        with pytest.raises(ReservationError):
            ledger.reserve("t1", bad_amt, ttl=bad_ttl, idempotency_key="x")
    ok = ledger.reserve("t1", 10, ttl=10, idempotency_key="x")
    assert ok.amount == 10


# README.md: "release(res_id) requires status == \"reserved\" and not expired (else ReservationError), sets status=\"released\", and frees the full res.amount."
def test_release_after_short_window_rollover_frees_long_window():
    clock = ManualClock(55)
    ledger = QuotaLedger(clock, [WindowSpec("min", 60, 100), WindowSpec("hour", 3600, 100)])
    res = ledger.reserve("t1", 70, ttl=20)
    clock.advance(10)  # now = 65 (new min, same hour)
    assert ledger.remaining("t1", "hour") == 30
    released = ledger.release(res.id)
    assert released.status == "released"
    assert ledger.remaining("t1", "hour") == 100
    assert ledger.remaining("t1", "min") == 100


# README.md: "WindowSpec(name: str, duration: int, limit: int) — duration > 0, limit >= 0, both integers (not bool); else raise ValueError."
# README.md: "period_start(ts, duration) = (ts // duration) * duration"
def test_window_spec_validation_and_negative_period_start():
    from quotaledger import period_start

    assert period_start(-1, 60) == -60
    assert period_start(-60, 60) == -60
    for bad_dur, bad_lim in [(0, 10), (-5, 10), (True, 10), (60, -1), (60, False)]:
        with pytest.raises(ValueError):
            WindowSpec("w", bad_dur, bad_lim)
