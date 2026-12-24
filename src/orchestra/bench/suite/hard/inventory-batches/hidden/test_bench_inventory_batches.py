import pytest

from stocklot import (
    ExpiredStockError,
    InsufficientStockError,
    ManualClock,
    ReservationError,
    ReturnError,
    Warehouse,
)


# README.md: "Perishable batches with the earliest expiry are picked before later-expiring ones; non-perishable batches (expires_at is None) come after all perishable batches."
def test_fefo_order_puts_earliest_expiry_first_and_non_perishable_last():
    wh = Warehouse(ManualClock(0.0))
    wh.receive("nop", "sku", 5, expires_at=None)
    wh.receive("late", "sku", 5, expires_at=50.0)
    wh.receive("soon", "sku", 5, expires_at=20.0)
    ship = wh.pick("sku", 12)
    assert [(a.batch_id, a.qty) for a in ship.allocations] == [
        ("soon", 5),
        ("late", 5),
        ("nop", 2),
    ]


# README.md: "A batch is expired when expires_at is not None and clock.now >= expires_at."
def test_batch_expires_at_exact_boundary():
    clock = ManualClock(0.0)
    wh = Warehouse(clock)
    wh.receive("b1", "milk", 5, expires_at=10.0)
    clock.advance(10.0)
    assert wh.available("milk") == 0
    with pytest.raises(InsufficientStockError):
        wh.pick("milk", 1)


# README.md: "pick(sku, qty) immediately ships qty units from non-expired, unreserved stock in FEFO/FIFO order; it must never consume stock held by an active reservation."
def test_pick_never_steals_reserved_stock():
    wh = Warehouse(ManualClock(0.0))
    wh.receive("b1", "milk", 5, expires_at=50.0)
    wh.reserve("ord1", "milk", 4, hold_ttl=20.0)
    with pytest.raises(InsufficientStockError):
        wh.pick("milk", 2)
    ship = wh.pick("milk", 1)
    assert ship.qty == 1


# README.md: "A reservation is expired when clock.now >= reservation.expires_at. Expired reservations stop holding stock immediately"
def test_expired_reservation_frees_stock_and_cannot_commit():
    clock = ManualClock(0.0)
    wh = Warehouse(clock)
    wh.receive("b1", "milk", 5, expires_at=100.0)
    res = wh.reserve("ord1", "milk", 5, hold_ttl=10.0)
    assert wh.available("milk") == 0
    clock.advance(10.0)
    assert wh.available("milk") == 5
    with pytest.raises(ReservationError):
        wh.commit(res.reservation_id)


# README.md: "If any batch backing the reservation has expired (clock.now >= batch.expires_at) by commit time, raise ExpiredStockError and leave batch quantities unchanged"
def test_commit_fails_when_reserved_batch_expired_before_hold_ends():
    clock = ManualClock(0.0)
    wh = Warehouse(clock)
    wh.receive("soon", "milk", 3, expires_at=10.0)
    wh.receive("later", "milk", 5, expires_at=100.0)
    res = wh.reserve("ord1", "milk", 5, hold_ttl=50.0)
    clock.advance(10.0)
    with pytest.raises(ExpiredStockError):
        wh.commit(res.reservation_id)
    assert wh.available("milk") == 3  # 5 on 'later' minus 2 still held by active res


# README.md: "Returned units are attributed against the shipment's LotAllocation entries in reverse allocation order (last allocated / latest-expiring lot first)"
def test_partial_returns_reverse_order_and_quarantine_min_shelf_life():
    clock = ManualClock(0.0)
    wh = Warehouse(clock)
    wh.receive("b1", "yog", 3, expires_at=15.0)
    wh.receive("b2", "yog", 4, expires_at=40.0)
    ship = wh.pick("yog", 5)  # b1:3, b2:2
    clock.advance(10.0)  # remaining shelf: b1=5, b2=30
    r1 = wh.return_shipment(ship.shipment_id, 2, restock_min_shelf_life=10.0)
    assert (r1.restocked_qty, r1.quarantined_qty) == (2, 0)  # from b2
    r2 = wh.return_shipment(ship.shipment_id, 2, restock_min_shelf_life=10.0)
    assert (r2.restocked_qty, r2.quarantined_qty) == (0, 2)  # from b1 (5 < 10)
    assert wh.quarantined("yog") == 2
    assert wh.available("yog") == 4  # original 2 left on b2 + 2 restocked on b2


# README.md: "If the batch is non-perishable (expires_at is None), restock directly to batch.qty."
def test_non_perishable_return_always_restocks():
    clock = ManualClock(0.0)
    wh = Warehouse(clock)
    wh.receive("nop", "bolt", 5, expires_at=None)
    ship = wh.pick("bolt", 3)
    clock.advance(1000.0)
    rec = wh.return_shipment(ship.shipment_id, 3, restock_min_shelf_life=500.0)
    assert (rec.restocked_qty, rec.quarantined_qty) == (3, 0)
    assert wh.available("bolt") == 5


# README.md: "return_shipment(shipment_id, qty, restock_min_shelf_life=0.0) validates atomically before mutating state: unknown shipment_id, non-positive qty, or qty > remaining_returnable_qty raises ReturnError."
def test_excess_return_is_atomic():
    wh = Warehouse(ManualClock(0.0))
    wh.receive("b1", "bolt", 5, expires_at=None)
    ship = wh.pick("bolt", 2)
    wh.return_shipment(ship.shipment_id, 1)
    with pytest.raises(ReturnError):
        wh.return_shipment(ship.shipment_id, 2)
    assert wh.available("bolt") == 4
