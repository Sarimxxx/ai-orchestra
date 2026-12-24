"""Sequential full and partial credit notes against an invoice."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal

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
        for sku, qty in requested.items():
            if sku not in line_by_sku:
                raise CreditNoteError(f"unknown sku: {sku!r}")
            if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
                raise CreditNoteError(f"invalid quantity for {sku!r}: {qty!r}")
            if qty > self._remaining[sku]:
                raise CreditNoteError(f"quantity exceeds remaining for {sku!r}")

        new_remaining = dict(self._remaining)
        for sku, qty in requested.items():
            new_remaining[sku] -= qty
        is_closing = all(qty == 0 for qty in new_remaining.values())

        line_discounts = self.invoice.line_discounts()
        subtotal_minor = 0
        discount_minor = 0
        taxable_by_code: dict[str, int] = {}
        line_tax_by_code: dict[str, int] = {}
        rates_by_code: dict[str, TaxRate] = {}

        for line in self.invoice.lines:
            qty = requested.get(line.sku, 0)
            if qty == 0:
                continue
            net = line.unit_price.minor * qty
            raw_disc = Decimal(line_discounts[line.sku].minor) * qty / line.quantity
            disc = int(raw_disc.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
            subtotal_minor += net
            discount_minor += disc
            rates_by_code.setdefault(line.rate.code, line.rate)
            taxable = net - disc
            taxable_by_code[line.rate.code] = taxable_by_code.get(line.rate.code, 0) + taxable
            line_tax_by_code[line.rate.code] = line_tax_by_code.get(
                line.rate.code, 0
            ) + compute_tax_minor(taxable, line.rate)

        if is_closing:
            prior_discount = sum(n.discount_total.minor for n in self._notes)
            discount = Money(-(self.invoice.discount_total().minor + prior_discount), self.invoice.currency)
            invoice_tax = self.invoice.tax_breakdown()
            breakdown: dict[str, Money] = {}
            for code, expected in invoice_tax.items():
                prior_tax = sum(n.tax_breakdown.get(code, Money.zero(self.invoice.currency)).minor for n in self._notes)
                breakdown[code] = Money(-(expected.minor + prior_tax), self.invoice.currency)
        else:
            discount = Money(-discount_minor, self.invoice.currency)
            if self.invoice.tax_mode == "line":
                breakdown = {
                    code: Money(-amount, self.invoice.currency)
                    for code, amount in line_tax_by_code.items()
                }
            else:
                breakdown = {
                    code: Money(-compute_tax_minor(amount, rates_by_code[code]), self.invoice.currency)
                    for code, amount in taxable_by_code.items()
                }

        subtotal = Money(-subtotal_minor, self.invoice.currency)
        tax_total = Money(sum(m.minor for m in breakdown.values()), self.invoice.currency)
        total = subtotal - discount + tax_total
        self._remaining = new_remaining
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
