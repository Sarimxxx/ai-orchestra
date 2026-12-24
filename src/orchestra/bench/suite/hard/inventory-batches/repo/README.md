# stocklot

Batch-tracked warehouse inventory with expiry dates (FEFO/FIFO), time-limited
reservations, shipment commits, and shelf-life-aware partial returns.

## Public API

Exported from `stocklot`:

- Exceptions: `StockError(ValueError)`, `InsufficientStockError(StockError)`, `ExpiredStockError(StockError)`, `ReservationError(StockError)`, `ReturnError(StockError)`.
- Types: `ManualClock(start=0.0)` (`.now`, `.advance(seconds)`), `Batch`, `LotAllocation(batch_id, qty)`, `Reservation`, `Shipment`, `ReturnReceipt(shipment_id, restocked_qty, quarantined_qty)`.
- Warehouse: `Warehouse(clock: ManualClock)`:
  - `receive(batch_id: str, sku: str, qty: int, expires_at: float | None = None) -> Batch`
  - `available(sku: str) -> int`
  - `quarantined(sku: str) -> int`
  - `reserve(order_id: str, sku: str, qty: int, hold_ttl: float) -> Reservation`
  - `cancel_reservation(reservation_id: str) -> None`
  - `commit(reservation_id: str) -> Shipment`
  - `pick(sku: str, qty: int) -> Shipment`
  - `return_shipment(shipment_id: str, qty: int, *, restock_min_shelf_life: float = 0.0) -> ReturnReceipt`

## Rules

1. **Validation.** Quantities must be positive `int` (not `bool`), `hold_ttl > 0`, `restock_min_shelf_life >= 0`, and duplicate `batch_id` raises `StockError`. Invalid arguments leave warehouse state unchanged.
2. **Inclusive expiry boundary.**
   - A batch is **expired** when `expires_at is not None and clock.now >= expires_at`. At the exact instant `clock.now == expires_at`, the batch may not be allocated, reserved, picked, committed, or restocked.
   - A reservation is **expired** when `clock.now >= reservation.expires_at`. Expired reservations stop holding stock immediately (and are purged on demand).
3. **Allocation order (FEFO then FIFO).** Eligible non-expired batches are drawn in exact order:
   `(expires_at is None, expires_at if expires_at is not None else 0.0, received_seq, batch_id)`.
   Perishable batches with the earliest expiry are picked before later-expiring ones; non-perishable batches (`expires_at is None`) come after all perishable batches. Ties break by receipt order (`received_seq`), then `batch_id`.
4. **Availability and reservations.**
   - `available(sku)` is the sum, over the non-expired batches of `sku`, of what is left in the batch minus the units that **active (non-expired, non-cancelled, non-committed)** reservations hold **in that batch**. Units held in an expired batch do not reduce it.
   - `reserve(order_id, sku, qty, hold_ttl)` atomically reserves `qty` units across eligible batches in FEFO/FIFO order; raises `InsufficientStockError` without mutating state if `available(sku) < qty`.
   - `pick(sku, qty)` immediately ships `qty` units from **non-expired, unreserved** stock in FEFO/FIFO order; it must **never** consume stock held by an active reservation. Raises `InsufficientStockError` atomically if unreserved non-expired stock is insufficient.
   - `cancel_reservation(reservation_id)` releases held stock; unknown `reservation_id` or already-committed reservation raises `ReservationError`; cancelling an already-cancelled reservation is an idempotent no-op.
5. **Committing reservations.**
   - Unknown, cancelled, already-committed, or expired reservations raise `ReservationError` (leaving state unchanged).
   - If **any** batch backing the reservation has expired (`clock.now >= batch.expires_at`) by commit time, raise `ExpiredStockError`, leave batch quantities unchanged, and keep the reservation active (do not auto-cancel it; the caller decides whether to call `cancel_reservation`).
   - On success, deducts the exact reserved lot allocations from their batches, marks the reservation committed, and returns a `Shipment`.
6. **Partial returns and quarantine.**
   - `return_shipment(shipment_id, qty, restock_min_shelf_life=0.0)` validates atomically before mutating state: unknown `shipment_id`, non-positive `qty`, or `qty > remaining_returnable_qty` raises `ReturnError`.
   - Returned units are attributed against the shipment's `LotAllocation` entries in **reverse allocation order** (last allocated / latest-expiring lot first), tracking how many units of each lot have already been returned across multiple partial returns.
   - For each lot chunk returned:
     - If the batch is non-perishable (`expires_at is None`), restock directly to `batch.qty`.
     - If the batch is perishable and either `clock.now >= batch.expires_at` **or** `(batch.expires_at - clock.now) < restock_min_shelf_life`, route those units to `quarantined(sku)` instead of `batch.qty`.
     - Otherwise, restock those units back to `batch.qty`.
   - Returns `ReturnReceipt(shipment_id, restocked_qty, quarantined_qty)`.
