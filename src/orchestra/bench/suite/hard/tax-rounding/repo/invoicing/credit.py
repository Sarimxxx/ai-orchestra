"""Sequential full and partial credit notes against an invoice."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from invoicing.document import Invoice
from invoicing.money import Money
from invoicing.rates import TaxRate, compute_tax_minor


class CreditNoteError(ValueError):
    """Raised when a credit note request is invalid."""


@dataclass(frozen=True)
class CreditNote:
    currency: str
    lines: dict[str, int]
    subtotal: Money
    discount_total: Money
    tax_breakdown: dict[str, Money]
    tax_total: Money
    total: Money


class CreditLedger:
    def __init__(self, invoice: Invoice) -> None:
        self.invoice = invoice
        self._remaining: dict[str, int] = {line.sku: line.quantity for line in invoice.lines}
        self._notes: list[CreditNote] = []

    def remaining(self) -> dict[str, int]:
        return dict(self._remaining)

    def issue(self, quantities: Mapping[str, int] | None = None) -> CreditNote:
        if quantities is None:
            requested = {sku: qty for sku, qty in self._remaining.items() if qty > 0}
        else:
            requested = dict(quantities)
        if not requested:
            raise CreditNoteError("no quantities to credit")

        line_by_sku = {line.sku: line for line in self.invoice.lines}
        line_discounts = self.invoice.line_discounts()

        subtotal_minor = 0
        discount_minor = 0
        tax_by_code: dict[str, int] = {}
        rates_by_code: dict[str, TaxRate] = {}

        for sku, qty in requested.items():
            if sku not in line_by_sku:
                raise CreditNoteError(f"unknown sku: {sku!r}")
            if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
                raise CreditNoteError(f"invalid quantity for {sku!r}: {qty!r}")
            if qty > self._remaining[sku]:
                raise CreditNoteError(f"quantity exceeds remaining for {sku!r}")
            self._remaining[sku] -= qty

            line = line_by_sku[sku]
            net = line.unit_price.minor * qty
            raw_disc = Decimal(line_discounts[sku].minor) * qty / line.quantity
            disc = int(raw_disc.quantize(Decimal(1), rounding=ROUND_HALF_UP))
            subtotal_minor += net
            discount_minor += disc
            rates_by_code[line.rate.code] = line.rate
            tax_by_code[line.rate.code] = tax_by_code.get(line.rate.code, 0) + compute_tax_minor(
                net - disc, line.rate
            )

        breakdown = {code: Money(-amount, self.invoice.currency) for code, amount in tax_by_code.items()}
        tax_total = Money(sum(m.minor for m in breakdown.values()), self.invoice.currency)
        subtotal = Money(-subtotal_minor, self.invoice.currency)
        discount = Money(-discount_minor, self.invoice.currency)
        total = subtotal - discount + tax_total
        note = CreditNote(
            currency=self.invoice.currency,
            lines=requested,
            subtotal=subtotal,
            discount_total=discount,
            tax_breakdown=breakdown,
            tax_total=tax_total,
            total=total,
        )
        self._notes.append(note)
        return note
