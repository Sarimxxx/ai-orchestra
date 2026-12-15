"""VAT rates and the VAT of one amount."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ledger.money import Money


@dataclass(frozen=True)
class TaxRate:
    name: str
    percent: Decimal


STANDARD = TaxRate("standard", Decimal("20"))
REDUCED = TaxRate("reduced", Decimal("10"))
ZERO = TaxRate("zero", Decimal("0"))


def vat(amount: Money, rate: TaxRate) -> Money:
    """VAT on ``amount`` at ``rate`` (README rule 2)."""
    return amount.percent(rate.percent)
