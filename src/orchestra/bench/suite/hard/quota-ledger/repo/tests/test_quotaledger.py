from quotaledger import ManualClock, QuotaLedger, WindowSpec


def test_basic_reserve_and_commit():
    clock = ManualClock(0)
    ledger = QuotaLedger(clock, [WindowSpec("min", 60, 100)])
    res = ledger.reserve("t1", 40, ttl=30)
    assert ledger.usage("t1", "min") == 0
    assert ledger.remaining("t1", "min") == 60
    ledger.commit(res.id, 25)
    assert ledger.usage("t1", "min") == 25
    assert ledger.remaining("t1", "min") == 75
