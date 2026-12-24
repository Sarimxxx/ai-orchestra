"""Deduplication and stream state store."""

from __future__ import annotations

from hookbox.models import WebhookEvent


class EventStore:
    """Tracks processed events with TTL, buffers, retries, cursors, and DLQ."""

    def __init__(self) -> None:
        self.processed: dict[str, tuple[WebhookEvent, float]] = {}
        self.cursors: dict[str, int] = {}
        self.buffers: dict[str, dict[int, WebhookEvent]] = {}
        self.pending_retry: dict[str, tuple[WebhookEvent, int]] = {}
        self.dlq_items: list[WebhookEvent] = []
        self.attempts: dict[str, int] = {}

    def mark_seen_early(self, event: WebhookEvent) -> None:
        """Record an event ID immediately on receipt before handler invocation.

        WARNING: This helper is only safe for at-most-once fire-and-forget
        pipelines. It breaks retries after handler failure and ignores dedup
        TTLs and payload conflict checks.
        """
        raise NotImplementedError("do not use mark_seen_early for reliable delivery")

    def purge_expired(self, now: float, dedup_ttl: float) -> None:
        expired = [
            eid for eid, (_ev, ts) in self.processed.items() if now >= ts + dedup_ttl
        ]
        for eid in expired:
            del self.processed[eid]

    def mark_processed(self, event: WebhookEvent, now: float) -> None:
        self.processed[event.event_id] = (event, now)
        self.attempts.pop(event.event_id, None)

    def find_known(self, event_id: str, now: float, dedup_ttl: float) -> WebhookEvent | None:
        self.purge_expired(now, dedup_ttl)
        proc = self.processed.get(event_id)
        if proc is not None:
            return proc[0]
        for ev, _att in self.pending_retry.values():
            if ev.event_id == event_id:
                return ev
        for buf in self.buffers.values():
            for ev in buf.values():
                if ev.event_id == event_id:
                    return ev
        for ev in self.dlq_items:
            if ev.event_id == event_id:
                return ev
        return None

    def cursor(self, stream_id: str) -> int:
        """Return the next expected sequence number for ``stream_id``."""
        return self.cursors.get(stream_id, 1)

    def set_cursor(self, stream_id: str, value: int) -> None:
        """Set the next expected sequence number for ``stream_id``."""
        self.cursors[stream_id] = value

    def buffered_for_stream(self, stream_id: str) -> list[WebhookEvent]:
        """Return buffered out-of-order events for ``stream_id`` sorted by ``seq``."""
        buf = self.buffers.get(stream_id, {})
        return [buf[seq] for seq in sorted(buf)]

    def buffer_size(self, stream_id: str | None = None) -> int:
        """Return count of buffered events globally or for one stream."""
        if stream_id is not None:
            return len(self.buffers.get(stream_id, ()))
        return sum(len(buf) for buf in self.buffers.values())

    def pending_retry_for(self, stream_id: str) -> tuple[WebhookEvent, int] | None:
        """Return the pending failed head event and attempt count for ``stream_id``."""
        return self.pending_retry.get(stream_id)

    def get_attempts(self, event_id: str) -> int:
        """Return recorded delivery attempts for ``event_id``."""
        return self.attempts.get(event_id, 0)

    def clear_stream_buffer(self, stream_id: str) -> None:
        """Remove all buffered events for ``stream_id``."""
        self.buffers.pop(stream_id, None)

    def known_streams(self) -> list[str]:
        """Return sorted stream IDs referenced in cursors, buffers, or retries."""
        names = set(self.cursors) | set(self.buffers) | set(self.pending_retry)
        for ev in self.dlq_items:
            names.add(ev.stream_id)
        return sorted(names)

    def dlq_count(self, stream_id: str | None = None) -> int:
        """Return count of dead-lettered events globally or for one stream."""
        if stream_id is None:
            return len(self.dlq_items)
        return sum(1 for ev in self.dlq_items if ev.stream_id == stream_id)

    def processed_count(self) -> int:
        """Return number of entries currently in the processed dedup cache."""
        return len(self.processed)
