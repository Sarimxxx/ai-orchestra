# quotaledger

Multi-window quota ledger supporting atomic capacity reservations, expiry, partial commit with refund of unused quota, and per-tenant idempotency keys.

## Public API

* `QuotaError(Exception)` — base exception.
* `QuotaExceeded(QuotaError)` — raised when a reservation cannot fit in a window; exposes attribute `window_name: str`.
* `ReservationError(QuotaError)` — raised on invalid reservation operations (unknown ID, expired, already finalized, bad `actual`, conflicting idempotency amount).
* `ManualClock(now: int = 0)` — integer-second clock with `now() -> int` and `advance(seconds: int) -> int` (negative raises `ValueError`).
* `WindowSpec(name: str, duration: int, limit: int)` — `duration > 0`, `limit >= 0`, both integers (not `bool`); else raise `ValueError`.
* `period_start(ts: int, duration: int) -> int` — start of the tumbling window that contains `ts`.
* `Reservation(id: str, tenant: str, amount: int, created_at: int, expires_at: int, status: str, committed: int = 0, idempotency_key: str | None = None)`.
  * `status` in `{"reserved", "committed", "released", "expired"}`.
* `QuotaLedger(clock: ManualClock, windows: Sequence[WindowSpec])`:
  * `reserve(tenant: str, amount: int, *, ttl: int = 60, idempotency_key: str | None = None) -> Reservation`
  * `commit(reservation_id: str, actual: int) -> Reservation`
  * `release(reservation_id: str) -> Reservation`
  * `get(reservation_id: str) -> Reservation` (returns reservation with up-to-date `status`, raising `ReservationError` if unknown)
  * `usage(tenant: str, window_name: str) -> int` (**committed** usage only in the current period)
  * `remaining(tenant: str, window_name: str) -> int` (`max(0, limit - committed - active_unexpired_reserved)` in the current period)

## Window & Attribution Rules

1. Windows are fixed tumbling intervals `[k * duration, (k + 1) * duration)` where `k = ts // duration` (`period_start(ts, duration) = (ts // duration) * duration`).
2. **Atomic multi-window check**: `reserve()` checks **every** window in specification order. If any window lacks enough `remaining`, raise `QuotaExceeded(window_name=spec.name)` **without** creating a reservation, charging any window, or recording the idempotency key.
3. **Created-at period attribution**: A reservation belongs to the period containing `res.created_at` for **every** window. When `commit(res_id, actual)` runs later (even after a shorter window rolled over to a new period while a longer window has not!), the committed usage is recorded in the period containing `res.created_at`, **never** in the period containing `clock.now()`. Thus the new short window is not charged, and unused capacity (`res.amount - actual`) is immediately freed in the still-current long window.

## Reservation Lifecycle Rules

1. `amount` must be an integer `> 0` (not `bool`), and `ttl` must be an integer `> 0` (not `bool`); else raise `ReservationError`.
2. **Expiry**: a reservation with `expires_at = created_at + ttl` is **expired** iff `clock.now() >= expires_at`.
   * Expired reservations automatically stop counting toward `remaining()` and future `reserve()` calls (without needing an explicit `release()`).
   * Calling `commit()` or `release()` on an expired reservation sets its status to `"expired"` and raises `ReservationError`.
   * Calling `get()` on an expired `"reserved"` reservation reports `status="expired"`.
3. **Commit**: `commit(res_id, actual)`:
   * Requires `status == "reserved"` and not expired (else `ReservationError`).
   * Requires integer `0 <= actual <= res.amount` (not `bool`); otherwise raise `ReservationError` leaving the reservation **active** (`"reserved"`).
   * Sets `status="committed"`, `committed=actual`, and immediately releases `res.amount - actual`.
4. **Release**: `release(res_id)` requires `status == "reserved"` and not expired (else `ReservationError`), sets `status="released"`, and frees the full `res.amount`.
5. **Double-finalization**: committing or releasing a reservation whose status is already `"committed"`, `"released"`, or `"expired"` raises `ReservationError`.

## Idempotency Rules

1. `idempotency_key` is scoped **per tenant**: `(tenant, idempotency_key)`. Two different tenants may use the same key independently.
2. Repeating `reserve(tenant, amount, idempotency_key=key)` with the **same** `amount` returns the existing `Reservation` (with its **current** status, e.g. `"reserved"`, `"committed"`, `"released"`, or `"expired"`), **without** deducting quota again.
3. Repeating with the same `(tenant, key)` and a **different** `amount` raises `ReservationError`.
4. A failed `reserve()` (e.g. `QuotaExceeded` or invalid `amount`/`ttl`) must **never** record the idempotency key, so retrying later (after quota frees up or another reservation expires) succeeds cleanly.
