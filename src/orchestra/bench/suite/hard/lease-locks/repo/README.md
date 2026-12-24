# leaselock

In-memory distributed-style lease lock manager with fencing tokens, re-entrancy,
FIFO waiters, and a manual clock.

## Public API

Exported from `leaselock`:

- Exceptions: `LockError(ValueError)`, `LockBusyError(LockError)`, `LockNotHeldError(LockError)`, `LeaseExpiredError(LockError)`, `StaleTokenError(LockError)`.
- Types: `ManualClock(start=0.0)` (`.now`, `.advance(seconds)`), `Lease(resource, owner, fencing_token, expires_at, depth)`.
- Manager: `LeaseManager(clock: ManualClock, max_ttl: float | None = None)`:
  - `acquire(resource: str, owner: str, ttl: float) -> Lease`
  - `renew(resource: str, owner: str, token: int, ttl: float) -> Lease`
  - `release(resource: str, owner: str, token: int) -> bool`
  - `enqueue(resource: str, owner: str, ttl: float) -> None`
  - `cancel_waiter(resource: str, owner: str) -> bool`
  - `promote_expired() -> list[Lease]`
  - `validate_write(resource: str, token: int) -> None`
  - `inspect(resource: str) -> Lease | None`

## Rules

1. **TTL validation.** Every `ttl` passed to `acquire`, `renew`, or `enqueue` must be strictly positive (`ttl > 0`) and `<= max_ttl` when `max_ttl` is set; otherwise raise `ValueError`.
2. **Inclusive expiry boundary.** A lease is **expired** when `clock.now >= lease.expires_at`. At the exact instant `clock.now == expires_at`, the lease is no longer active. Its record stays in place (so the calls in rules 5 and 6 can report the expiry) until the lock is granted again.
3. **Monotonic fencing tokens.** Each resource has a strictly monotonic integer counter starting at `1` (`1, 2, 3, ...`). Every new lease grant (including after release, expiry, or waiter promotion) increments the counter. Tokens never reset or go backwards.
4. **Re-entrancy.**
   - If `owner` holds an **active (non-expired)** lease on `resource` and calls `acquire(resource, owner, ttl)`, `depth` increments by `1`, `fencing_token` stays the **same**, and `expires_at` becomes `max(lease.expires_at, clock.now + ttl)` (re-entry never shortens the lease).
   - If `owner`'s previous lease has **expired** (`clock.now >= expires_at`), calling `acquire` treats the lock as free: any queued waiter is promoted first (raising `LockBusyError` if another waiter is ahead), otherwise `owner` receives a **fresh** lease with `depth=1` and a **new** fencing token.
5. **Renew and release.**
   - If no lease record exists for `resource` (never granted, or fully released), raise `LockNotHeldError`.
   - If a lease exists and `token < high_water_token`, raise `StaleTokenError` (even if `owner` matches the current holder).
   - If `owner` does not match the current lease holder: if the lease is expired raise `LeaseExpiredError`, otherwise raise `LockNotHeldError`.
   - If the current lease is expired (`clock.now >= expires_at`), raise `LeaseExpiredError`.
   - `renew` sets `expires_at = clock.now + ttl` and keeps `depth` and `fencing_token` unchanged.
   - `release` decrements `depth`:
     - If `depth > 0`, returns `False` and keeps the lock held.
     - If `depth == 0`, removes the lease, promotes the earliest FIFO waiter (if any), and returns `True`.
6. **Fenced writes (`validate_write`).**
   - If `token < high_water_token` for `resource`, raise `StaleTokenError`.
   - If there is no current lease, raise `LockNotHeldError`.
   - If the current lease is expired (`clock.now >= expires_at`), raise `LeaseExpiredError`.
   - If `token != current.fencing_token`, raise `StaleTokenError`.
   - Otherwise return `None`.
7. **Fair FIFO waiter queue.**
   - `enqueue(resource, owner, ttl)` adds `(owner, ttl)` to the back of `resource`'s wait queue (duplicate `owner` raises `LockError`).
   - Whenever a lock is released (`depth == 0`) or expires (`promote_expired()`, `acquire()`, or `inspect()`), if waiters exist for that resource, the earliest waiter is removed from the queue and immediately granted a lease with `depth=1`, a new `fencing_token`, and `expires_at = clock.now + waiter.ttl`.
   - A non-waiter calling `acquire` when waiters are queued (and the lock is free or expired) cannot barge ahead: the earliest waiter is promoted instead and `acquire` raises `LockBusyError`.
   - If the earliest queued waiter itself calls `acquire` on a free or expired lock, it is removed from the queue and granted the lease.
   - `cancel_waiter(resource, owner)` removes `owner` from the queue and returns `True` if present, `False` otherwise.
   - `inspect(resource)` promotes expired locks first and returns the active `Lease` or `None`.
