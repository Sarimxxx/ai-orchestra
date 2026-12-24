# hookbox

Webhook event receiver with TTL deduplication, strict per-stream ordering,
handler-failure retries, dead-letter queue (DLQ), and re-entrancy protection.

## Public API

Exported from `hookbox`:

- Exceptions: `WebhookError(ValueError)`, `PayloadConflictError(WebhookError)`, `SequenceConflictError(WebhookError)`, `ReentrancyError(WebhookError)`.
- Types:
  - `ManualClock(start=0.0)` (`.now`, `.advance(seconds)`).
  - `WebhookEvent(event_id: str, stream_id: str, seq: int, payload: Any)`.
  - `DeliveryResult(status: str, delivered_ids: tuple[str, ...], error: str | None = None)`.
- Receiver: `WebhookReceiver(handler: Callable[[WebhookEvent], Any], clock: ManualClock, *, dedup_ttl: float = 3600.0, max_attempts: int = 3, advance_on_dlq: bool = False)`:
  - `receive(event: WebhookEvent) -> DeliveryResult`
  - `retry_failed(stream_id: str) -> DeliveryResult`
  - `skip_dead_letter(stream_id: str) -> DeliveryResult`
  - `replay_dlq(event_id: str) -> DeliveryResult`
  - `dlq(stream_id: str | None = None) -> list[WebhookEvent]`
  - `stream_cursor(stream_id: str) -> int` (next expected `seq`, starting at `1`)

## Rules

1. **Validation.** `seq` must be a positive integer (`>= 1`, not `bool`); `dedup_ttl > 0`; `max_attempts >= 1`. Violations raise `WebhookError`.
2. **Re-entrancy guard.** If `receive(event)` is called for a `stream_id` whose handler is currently executing on the same receiver, raise `ReentrancyError` immediately without modifying stream state.
3. **Deduplication and payload conflict checks (checked BEFORE stale check).**
   - A processed event remains in the deduplication cache while `clock.now < processed_at + dedup_ttl`. At `clock.now >= processed_at + dedup_ttl`, the cache entry expires.
   - Events currently **buffered**, **pending retry**, or in the **DLQ** are also known active events.
   - If `event.event_id` matches any live cache entry or active event:
     - If `(stream_id, seq, payload)` matches identically (strict recursive equality comparing `bool` vs `int` types distinctly), return `DeliveryResult("duplicate", ())` without invoking the handler.
     - If **any** of `(stream_id, seq, payload)` differs, raise `PayloadConflictError` (even if `event.seq < stream_cursor(stream_id)`).
   - **Critical:** An event is recorded in the deduplication cache **only when the handler succeeds**. A failed delivery never starts the dedup TTL.
4. **Strict per-stream ordering (`seq = 1, 2, 3, ...`).**
   - Each stream starts expecting `seq == 1` (`stream_cursor(stream_id) == 1`).
   - If `event.seq < expected` (and `event_id` is not known/conflicting per rule 3): return `DeliveryResult("stale", ())` without invoking the handler.
   - If `event.seq > expected`:
     - If another buffered event with a different `event_id` already occupies `(stream_id, event.seq)`, raise `SequenceConflictError`.
     - Store `event` in the stream buffer and return `DeliveryResult("buffered", ())`.
   - If `event.seq == expected`:
     - If another event with a different `event_id` blocks the stream at `expected` (pending retry, or in the DLQ), raise `SequenceConflictError`: only the recovery methods of rule 6 move a blocked stream.
     - Otherwise deliver immediately.
5. **Delivery, failure, head-of-line blocking, and DLQ.**
   - When the handler succeeds on `event`:
     - Record `event` in the dedup cache with `processed_at = clock.now`.
     - Advance `stream_cursor(stream_id)` to `event.seq + 1`.
     - Drain consecutive buffered events (`seq = cursor, cursor + 1, ...`) in ascending order until a gap is reached or a drained event fails.
     - If all drained events succeed, return `DeliveryResult("delivered", tuple(all_delivered_ids))`.
     - If a drained event fails mid-drain, stop draining immediately and return `DeliveryResult("failed" | "dead_lettered", tuple(delivered_so_far), error=str(exc))`.
   - When the handler raises an exception on `event`:
     - Do **not** record `event` in the dedup cache and do **not** advance `stream_cursor(stream_id)` (unless DLQ with `advance_on_dlq=True`).
     - Increment `attempts` for `event`.
     - If `attempts < max_attempts`: keep `event` as pending retry at the head of the stream (so buffered `seq + 1...` stay blocked) and return `DeliveryResult("failed", tuple(delivered_so_far), error=str(exc))`.
     - If `attempts >= max_attempts`: move `event` to the DLQ and remove it from pending retry.
       - If `advance_on_dlq=True`, advance `stream_cursor` to `event.seq + 1`, drain consecutive buffered events, and return `DeliveryResult("dead_lettered", tuple(delivered_so_far), error=str(exc))`.
       - If `advance_on_dlq=False`, keep `stream_cursor` blocked at `event.seq` until `skip_dead_letter(stream_id)` or `replay_dlq(event_id)` is called; return `DeliveryResult("dead_lettered", tuple(delivered_so_far), error=str(exc))`.
   - Receiving the exact same failing event again while it is pending retry returns `"duplicate"` (per rule 3); use `retry_failed(stream_id)` to retry the pending head event.
6. **Recovery methods.**
   - `retry_failed(stream_id)`: retries the stream's pending failed head event (raises `WebhookError` if none pending). Follows rule 5 (on success advances cursor and drains consecutive buffered events; on failure increments attempts and may DLQ).
   - `skip_dead_letter(stream_id)`: requires the stream cursor to be blocked by a DLQ event at `expected` (raises `WebhookError` otherwise). Advances `stream_cursor` past that DLQ event (keeping the event in the DLQ list for inspection) and drains consecutive buffered events, returning `DeliveryResult("delivered", ...)` (or `"failed"`/`"dead_lettered"` if a drained event fails).
   - `replay_dlq(event_id)`: finds `event` in the DLQ (raises `WebhookError` if not found), invokes the handler on it, and on success removes it from the DLQ, records it in the dedup cache at `clock.now`, and if `event.seq == stream_cursor(event.stream_id)` advances the cursor and drains consecutive buffered events. Returns `DeliveryResult("delivered", ...)` or `DeliveryResult("failed", (), error=str(exc))` (leaving it in the DLQ on failure).
   - `dlq(stream_id=None)` returns DLQ events in the order they were dead-lettered (optionally filtered by `stream_id`).
