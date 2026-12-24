"""Tax rate definitions and tax rounding."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal


@dataclass(frozen=True)
class TaxRate:
    code: str
    percent: Decimal


def compute_tax_minor(taxable_minor: int, rate: TaxRate) -> int:
    """Compute tax in minor units on ``taxable_minor`` at ``rate`` (README.md rule 1)."""
    raw = Decimal(taxable_minor) * rate.percent / Decimal(100)
    return int(raw.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
