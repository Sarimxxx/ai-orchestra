"""Data models for batches, reservations, shipments, and returns."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Batch:
    """A single inventory lot."""

    batch_id: str
    sku: str
    qty: int
    expires_at: float | None
    received_seq: int

    def is_expired(self, now: float) -> bool:
        """Authoritative inclusive expiry check: expired when ``now >= expires_at``."""
        return self.expires_at is not None and now >= self.expires_at


@dataclass(frozen=True)
class LotAllocation:
    """Quantity drawn from a specific batch."""

    batch_id: str
    qty: int


@dataclass
class Reservation:
    """A time-limited stock reservation."""

    reservation_id: str
    order_id: str
    sku: str
    qty: int
    expires_at: float
    allocations: tuple[LotAllocation, ...]
    status: str = "active"  # active, cancelled, committed


@dataclass
class Shipment:
    """A shipped order with batch provenance."""

    shipment_id: str
    sku: str
    qty: int
    allocations: tuple[LotAllocation, ...]
    returned_by_index: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class ReturnReceipt:
    """Outcome of a shipment return."""

    shipment_id: str
    restocked_qty: int
    quarantined_qty: int
