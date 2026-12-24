"""Webhook receiver."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from hookbox.clock import ManualClock
from hookbox.errors import WebhookError
from hookbox.models import DeliveryResult, WebhookEvent
from hookbox.store import EventStore


class WebhookReceiver:
    """Processes incoming webhook events."""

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

    def receive(self, event: WebhookEvent) -> DeliveryResult:
        if isinstance(event.seq, bool) or not isinstance(event.seq, int) or event.seq < 1:
            raise WebhookError("seq must be a positive int")
        if event.event_id in self._store.seen_early:
            return DeliveryResult("duplicate", ())
        self._store.mark_seen_early(event)
        try:
            self._handler(event)
        except Exception as exc:
            return DeliveryResult("failed", (), error=str(exc))
        self._store.set_cursor(event.stream_id, event.seq + 1)
        return DeliveryResult("delivered", (event.event_id,))

    def retry_failed(self, stream_id: str) -> DeliveryResult:
        raise WebhookError(f"no pending failed event for stream {stream_id!r}")

    def skip_dead_letter(self, stream_id: str) -> DeliveryResult:
        raise WebhookError(f"no dead-lettered event blocking stream {stream_id!r}")

    def replay_dlq(self, event_id: str) -> DeliveryResult:
        raise WebhookError(f"event {event_id!r} not found in DLQ")
