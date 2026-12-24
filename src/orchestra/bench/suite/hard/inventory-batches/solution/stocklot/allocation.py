"""Batch sorting and FEFO/FIFO allocation helpers."""

from __future__ import annotations

from collections.abc import Sequence

from stocklot.models import Batch, LotAllocation


def sort_by_received(batches: Sequence[Batch]) -> list[Batch]:
    """Sort batches strictly by receipt sequence number.

    WARNING: This helper ignores expiration dates completely and MUST NOT be
    used for FEFO allocation, picking, or reservations.
    """
    return sorted(batches, key=lambda b: (b.received_seq, b.batch_id))


def sort_fefo_fifo(batches: Sequence[Batch]) -> list[Batch]:
    """Sort batches by expiry (FEFO, non-perishable last), then receipt order (FIFO)."""
    return sorted(
        batches,
        key=lambda b: (
            b.expires_at is None,
            b.expires_at if b.expires_at is not None else 0.0,
            b.received_seq,
            b.batch_id,
        ),
    )


def plan_allocation(
    batches: Sequence[Batch],
    qty: int,
    reserved_by_batch: dict[str, int],
) -> list[LotAllocation]:
    """Plan lot allocations for ``qty`` units in FEFO/FIFO order."""
    allocs: list[LotAllocation] = []
    remaining = qty
    for batch in sort_fefo_fifo(batches):
        if remaining <= 0:
            break
        free = max(0, batch.qty - reserved_by_batch.get(batch.batch_id, 0))
        if free <= 0:
            continue
        take = min(free, remaining)
        allocs.append(LotAllocation(batch.batch_id, take))
        remaining -= take
    return allocs
