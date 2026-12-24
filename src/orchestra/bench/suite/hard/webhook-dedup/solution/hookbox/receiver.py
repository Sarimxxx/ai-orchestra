"""Webhook receiver with TTL dedup, strict ordering, retries, DLQ, and re-entrancy guard."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from hookbox.clock import ManualClock
from hookbox.errors import (
    PayloadConflictError,
    ReentrancyError,
    SequenceConflictError,
    WebhookError,
)
from hookbox.models import DeliveryResult, WebhookEvent, events_equal
from hookbox.store import EventStore


class WebhookReceiver:
    """Processes incoming webhook events reliably and in strict stream order."""

    def __init__(
        self,
        handler: Callable[[WebhookEvent], Any],
        clock: ManualClock,
        *,
        dedup_ttl: float = 3600.0,
        max_attempts: int = 3,
        advance_on_dlq: bool = False,
    ) -> None:
        if dedup_ttl <= 0:
            raise WebhookError("dedup_ttl must be positive")
        if max_attempts < 1:
            raise WebhookError("max_attempts must be at least 1")
        self._handler = handler
        self._clock = clock
        self._dedup_ttl = float(dedup_ttl)
        self._max_attempts = max_attempts
        self._advance_on_dlq = advance_on_dlq
        self._store = EventStore()
        self._in_flight: set[str] = set()

    def stream_cursor(self, stream_id: str) -> int:
        return self._store.cursor(stream_id)

    def dlq(self, stream_id: str | None = None) -> list[WebhookEvent]:
        """Return dead-lettered events in insertion order, optionally filtered by stream."""
        if stream_id is None:
            return list(self._store.dlq_items)
        return [e for e in self._store.dlq_items if e.stream_id == stream_id]

    def buffered(self, stream_id: str) -> list[WebhookEvent]:
        """Return out-of-order buffered events for ``stream_id`` sorted by ``seq``."""
        return self._store.buffered_for_stream(stream_id)

    def has_pending_retry(self, stream_id: str) -> bool:
        """Return True if ``stream_id`` has a failed head event waiting for retry."""
        return self._store.pending_retry_for(stream_id) is not None

    def _invoke(self, event: WebhookEvent) -> str | None:
        self._in_flight.add(event.stream_id)
        try:
            self._handler(event)
            return None
        except Exception as exc:
            return str(exc)
        finally:
            self._in_flight.discard(event.stream_id)

    def _handle_failure(
        self, event: WebhookEvent, err: str, delivered: list[str]
    ) -> DeliveryResult:
        attempts = self._store.attempts.get(event.event_id, 0) + 1
        self._store.attempts[event.event_id] = attempts
        if attempts < self._max_attempts:
            self._store.pending_retry[event.stream_id] = (event, attempts)
            return DeliveryResult("failed", tuple(delivered), error=err)
        self._store.pending_retry.pop(event.stream_id, None)
        self._store.dlq_items.append(event)
        if self._advance_on_dlq:
            self._store.set_cursor(event.stream_id, event.seq + 1)
            status, err2 = self._drain_buffer(event.stream_id, delivered)
            return DeliveryResult("dead_lettered", tuple(delivered), error=err2 or err)
        return DeliveryResult("dead_lettered", tuple(delivered), error=err)

    def _drain_buffer(
        self, stream_id: str, delivered: list[str]
    ) -> tuple[str, str | None]:
        buf = self._store.buffers.get(stream_id)
        if not buf:
            return "delivered", None
        while True:
            expected = self._store.cursor(stream_id)
            nxt = buf.get(expected)
            if nxt is None:
                return "delivered", None
            del buf[expected]
            err = self._invoke(nxt)
            if err is not None:
                res = self._handle_failure(nxt, err, delivered)
                return res.status, res.error
            self._store.mark_processed(nxt, self._clock.now)
            self._store.set_cursor(stream_id, expected + 1)
            delivered.append(nxt.event_id)

    def _deliver_head(self, event: WebhookEvent) -> DeliveryResult:
        delivered: list[str] = []
        err = self._invoke(event)
        if err is not None:
            return self._handle_failure(event, err, delivered)
        self._store.pending_retry.pop(event.stream_id, None)
        self._store.mark_processed(event, self._clock.now)
        self._store.set_cursor(event.stream_id, event.seq + 1)
        delivered.append(event.event_id)
        status, drain_err = self._drain_buffer(event.stream_id, delivered)
        return DeliveryResult(status, tuple(delivered), error=drain_err)

    def receive(self, event: WebhookEvent) -> DeliveryResult:
        if isinstance(event.seq, bool) or not isinstance(event.seq, int) or event.seq < 1:
            raise WebhookError("seq must be a positive int")
        if event.stream_id in self._in_flight:
            raise ReentrancyError(f"re-entrant receive on stream {event.stream_id!r}")

        known = self._store.find_known(event.event_id, self._clock.now, self._dedup_ttl)
        if known is not None:
            if events_equal(known, event):
                return DeliveryResult("duplicate", ())
            raise PayloadConflictError(f"event_id {event.event_id!r} reused with different content")

        expected = self._store.cursor(event.stream_id)
        if event.seq < expected:
            return DeliveryResult("stale", ())
        if event.seq > expected:
            buf = self._store.buffers.setdefault(event.stream_id, {})
            existing = buf.get(event.seq)
            if existing is not None and existing.event_id != event.event_id:
                raise SequenceConflictError(
                    f"stream {event.stream_id!r} seq {event.seq} already buffered as {existing.event_id!r}"
                )
            buf[event.seq] = event
            return DeliveryResult("buffered", ())

        pending = self._store.pending_retry.get(event.stream_id)
        if pending is not None or self._dead_at(event.stream_id, expected) is not None:
            raise SequenceConflictError(
                f"stream {event.stream_id!r} is blocked at seq {expected} by another event"
            )
        return self._deliver_head(event)

    def _dead_at(self, stream_id: str, seq: int) -> WebhookEvent | None:
        return next(
            (e for e in self._store.dlq_items if e.stream_id == stream_id and e.seq == seq),
            None,
        )

    def retry_failed(self, stream_id: str) -> DeliveryResult:
        pending = self._store.pending_retry.get(stream_id)
        if pending is None:
            raise WebhookError(f"no pending failed event for stream {stream_id!r}")
        return self._deliver_head(pending[0])

    def skip_dead_letter(self, stream_id: str) -> DeliveryResult:
        expected = self._store.cursor(stream_id)
        if self._dead_at(stream_id, expected) is None:
            raise WebhookError(f"no dead-lettered event blocking stream {stream_id!r}")
        self._store.set_cursor(stream_id, expected + 1)
        delivered: list[str] = []
        status, err = self._drain_buffer(stream_id, delivered)
        return DeliveryResult(status, tuple(delivered), error=err)

    def replay_dlq(self, event_id: str) -> DeliveryResult:
        idx = next(
            (i for i, e in enumerate(self._store.dlq_items) if e.event_id == event_id),
            None,
        )
        if idx is None:
            raise WebhookError(f"event {event_id!r} not found in DLQ")
        event = self._store.dlq_items[idx]
        err = self._invoke(event)
        if err is not None:
            return DeliveryResult("failed", (), error=err)
        self._store.dlq_items.pop(idx)
        self._store.mark_processed(event, self._clock.now)
        delivered = [event.event_id]
        if event.seq == self._store.cursor(event.stream_id):
            self._store.set_cursor(event.stream_id, event.seq + 1)
            status, drain_err = self._drain_buffer(event.stream_id, delivered)
            return DeliveryResult(status, tuple(delivered), error=drain_err)
        return DeliveryResult("delivered", tuple(delivered))
