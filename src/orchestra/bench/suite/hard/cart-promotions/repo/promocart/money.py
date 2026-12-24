"""Integer-cent arithmetic and rounding helpers."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal


def round_half_up(value: Decimal) -> int:
    """Round a Decimal to the nearest integer, half away from zero."""
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def percent_of(cents: int, percent: int | str | Decimal) -> int:
    """Compute ``percent`` percent of ``cents``, rounded half up."""
    exact = Decimal(cents) * Decimal(str(percent)) / Decimal(100)
    return round_half_up(exact)


def prorate_floor(total_cents: int, part: int, whole: int) -> int:
    """Share of ``total_cents`` for ``part`` of ``whole``, rounded down."""
    if whole <= 0:
        return 0
    return (total_cents * part) // whole


def allocate_largest_remainder(amount_cents: int, weights: Sequence[int]) -> list[int]:
    """Allocate ``amount_cents`` proportionally to non-negative ``weights``."""
    total_w = sum(weights)
    if total_w <= 0 or amount_cents <= 0:
        return [0 for _ in weights]
    return [prorate_floor(amount_cents, w, total_w) for w in weights]
