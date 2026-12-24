"""Data models for webhook events and delivery results."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WebhookEvent:
    """An incoming webhook event."""

    event_id: str
    stream_id: str
    seq: int
    payload: Any


@dataclass(frozen=True)
class DeliveryResult:
    """Result returned from receive/retry/skip/replay operations."""

    status: str  # delivered, duplicate, buffered, stale, failed, dead_lettered
    delivered_ids: tuple[str, ...]
    error: str | None = None


    def is_success(self) -> bool:
        """Return True when the result represents successful delivery or dedup."""
        return self.status in ("delivered", "duplicate")

    def has_error(self) -> bool:
        """Return True when the result carries a handler error message."""
        return self.error is not None


def validate_event(event: WebhookEvent) -> None:
    """Validate structural invariants of an incoming WebhookEvent."""
    if not isinstance(event.event_id, str) or not event.event_id:
        raise ValueError("event_id must be a non-empty string")
    if not isinstance(event.stream_id, str) or not event.stream_id:
        raise ValueError("stream_id must be a non-empty string")
    if isinstance(event.seq, bool) or not isinstance(event.seq, int) or event.seq < 1:
        raise ValueError("seq must be a positive integer")


def events_equal(a: WebhookEvent, b: WebhookEvent) -> bool:
    """Strict equality check comparing stream, seq, and payload types."""
    if a.stream_id != b.stream_id or a.seq != b.seq:
        return False
    return _strict_val_eq(a.payload, b.payload)


def _strict_val_eq(x: Any, y: Any) -> bool:
    if isinstance(x, bool) or isinstance(y, bool):
        return type(x) is type(y) and x == y
    if type(x) is not type(y):
        return False
    if isinstance(x, list):
        return len(x) == len(y) and all(_strict_val_eq(i, j) for i, j in zip(x, y, strict=True))
    if isinstance(x, dict):
        return x.keys() == y.keys() and all(_strict_val_eq(x[k], y[k]) for k in x)
    return x == y
