from stocklot import ManualClock, Warehouse


def test_receive_and_pick():
    wh = Warehouse(ManualClock(0.0))
    wh.receive("b1", "milk", 10, expires_at=100.0)
    assert wh.available("milk") == 10
    ship = wh.pick("milk", 4)
    assert ship.qty == 4
    assert wh.available("milk") == 6


def test_reserve_and_commit():
    wh = Warehouse(ManualClock(0.0))
    wh.receive("b1", "milk", 10, expires_at=100.0)
    res = wh.reserve("o1", "milk", 6, hold_ttl=20.0)
    assert wh.available("milk") == 4
    ship = wh.commit(res.reservation_id)
    assert ship.qty == 6
    assert wh.available("milk") == 4
