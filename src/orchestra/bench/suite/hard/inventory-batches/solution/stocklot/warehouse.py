"""Warehouse service managing batches, reservations, picks, and returns."""

from __future__ import annotations

from stocklot.allocation import plan_allocation
from stocklot.clock import ManualClock
from stocklot.errors import (
    ExpiredStockError,
    InsufficientStockError,
    ReservationError,
    ReturnError,
    StockError,
)
from stocklot.models import Batch, Reservation, ReturnReceipt, Shipment


def _check_positive_int(val: int, name: str) -> None:
    if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
        raise StockError(f"{name} must be a positive int")


class Warehouse:
    """In-memory batch-tracked warehouse."""

    def __init__(self, clock: ManualClock) -> None:
        self._clock = clock
        self._seq = 0
        self._batches: dict[str, Batch] = {}
        self._reservations: dict[str, Reservation] = {}
        self._shipments: dict[str, Shipment] = {}
        self._quarantine: dict[str, int] = {}

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq}"

    def receive(
        self, batch_id: str, sku: str, qty: int, expires_at: float | None = None
    ) -> Batch:
        _check_positive_int(qty, "qty")
        if batch_id in self._batches:
            raise StockError(f"duplicate batch_id: {batch_id!r}")
        self._seq += 1
        batch = Batch(batch_id, sku, qty, expires_at, self._seq)
        self._batches[batch_id] = batch
        return batch

    def _active_reserved_by_batch(self) -> dict[str, int]:
        held: dict[str, int] = {}
        now = self._clock.now
        for res in self._reservations.values():
            if res.status == "active" and now < res.expires_at:
                for alloc in res.allocations:
                    held[alloc.batch_id] = held.get(alloc.batch_id, 0) + alloc.qty
        return held

    def _sellable_batches(self, sku: str) -> list[Batch]:
        return [
            b
            for b in self._batches.values()
            if b.sku == sku and b.qty > 0 and not b.is_expired(self._clock.now)
        ]

    def available(self, sku: str) -> int:
        held = self._active_reserved_by_batch()
        return sum(max(0, b.qty - held.get(b.batch_id, 0)) for b in self._sellable_batches(sku))

    def quarantined(self, sku: str) -> int:
        return self._quarantine.get(sku, 0)

    def reserve(self, order_id: str, sku: str, qty: int, hold_ttl: float) -> Reservation:
        _check_positive_int(qty, "qty")
        if isinstance(hold_ttl, bool) or hold_ttl <= 0:
            raise StockError("hold_ttl must be positive")
        held = self._active_reserved_by_batch()
        batches = self._sellable_batches(sku)
        allocs = plan_allocation(batches, qty, held)
        if sum(a.qty for a in allocs) < qty:
            raise InsufficientStockError(f"insufficient stock for {sku!r}")
        res_id = self._next_id("res")
        res = Reservation(
            res_id, order_id, sku, qty, self._clock.now + float(hold_ttl), tuple(allocs)
        )
        self._reservations[res_id] = res
        return res

    def cancel_reservation(self, reservation_id: str) -> None:
        res = self._reservations.get(reservation_id)
        if res is None:
            raise ReservationError(f"unknown reservation: {reservation_id!r}")
        if res.status == "committed":
            raise ReservationError(f"reservation {reservation_id!r} already committed")
        res.status = "cancelled"

    def commit(self, reservation_id: str) -> Shipment:
        res = self._reservations.get(reservation_id)
        if res is None or res.status != "active":
            raise ReservationError(f"reservation {reservation_id!r} is not active")
        now = self._clock.now
        if now >= res.expires_at:
            raise ReservationError(f"reservation {reservation_id!r} has expired")
        for alloc in res.allocations:
            batch = self._batches[alloc.batch_id]
            if batch.is_expired(now):
                raise ExpiredStockError(f"batch {batch.batch_id!r} has expired")
        for alloc in res.allocations:
            self._batches[alloc.batch_id].qty -= alloc.qty
        res.status = "committed"
        ship_id = self._next_id("ship")
        shipment = Shipment(
            ship_id, res.sku, res.qty, res.allocations, [0] * len(res.allocations)
        )
        self._shipments[ship_id] = shipment
        return shipment

    def pick(self, sku: str, qty: int) -> Shipment:
        _check_positive_int(qty, "qty")
        held = self._active_reserved_by_batch()
        batches = self._sellable_batches(sku)
        allocs = plan_allocation(batches, qty, held)
        if sum(a.qty for a in allocs) < qty:
            raise InsufficientStockError(f"insufficient unreserved stock for {sku!r}")
        for alloc in allocs:
            self._batches[alloc.batch_id].qty -= alloc.qty
        ship_id = self._next_id("ship")
        shipment = Shipment(ship_id, sku, qty, tuple(allocs), [0] * len(allocs))
        self._shipments[ship_id] = shipment
        return shipment

    def return_shipment(
        self, shipment_id: str, qty: int, *, restock_min_shelf_life: float = 0.0
    ) -> ReturnReceipt:
        ship = self._shipments.get(shipment_id)
        if ship is None:
            raise ReturnError(f"unknown shipment: {shipment_id!r}")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
            raise ReturnError("return qty must be positive")
        if isinstance(restock_min_shelf_life, bool) or restock_min_shelf_life < 0:
            raise ReturnError("restock_min_shelf_life must be non-negative")
        remaining_ret = ship.qty - sum(ship.returned_by_index)
        if qty > remaining_ret:
            raise ReturnError("return qty exceeds shipped quantity")

        now = self._clock.now
        left = qty
        restocked = 0
        quarantined = 0
        # Reverse allocation order: latest-expiring lot first.
        for idx in range(len(ship.allocations) - 1, -1, -1):
            if left <= 0:
                break
            alloc = ship.allocations[idx]
            unreturned = alloc.qty - ship.returned_by_index[idx]
            if unreturned <= 0:
                continue
            take = min(unreturned, left)
            batch = self._batches[alloc.batch_id]
            ship.returned_by_index[idx] += take
            left -= take
            if batch.expires_at is None:
                batch.qty += take
                restocked += take
            elif now >= batch.expires_at or (batch.expires_at - now) < restock_min_shelf_life:
                self._quarantine[ship.sku] = self._quarantine.get(ship.sku, 0) + take
                quarantined += take
            else:
                batch.qty += take
                restocked += take

        return ReturnReceipt(shipment_id, restocked_qty=restocked, quarantined_qty=quarantined)
