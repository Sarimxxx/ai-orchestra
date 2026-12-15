"""Invoices: lines with a unit price, a quantity and a VAT rate."""

from __future__ import annotations

from dataclasses import dataclass, field

from ledger.errors import CurrencyMismatch
from ledger.money import Money, total
from ledger.tax import TaxRate, vat


@dataclass(frozen=True)
class Line:
    description: str
    unit_price: Money
    quantity: int
    rate: TaxRate

    @property
    def net(self) -> Money:
        return self.unit_price.times(self.quantity)

    @property
    def vat(self) -> Money:
        return vat(self.net, self.rate)

    @property
    def gross(self) -> Money:
        return self.net + self.vat


@dataclass
class Invoice:
    currency: str = "USD"
    lines: list[Line] = field(default_factory=list)

    def add(self, description: str, unit_price: Money, quantity: int, rate: TaxRate) -> Line:
        if unit_price.currency != self.currency:
            raise CurrencyMismatch(self.currency, unit_price.currency)
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        line = Line(description, unit_price, quantity, rate)
        self.lines.append(line)
        return line

    def subtotal(self) -> Money:
        return total([line.net for line in self.lines], self.currency)

    def _net_by_rate(self) -> dict[TaxRate, Money]:
        grouped: dict[TaxRate, Money] = {}
        for line in self.lines:
            grouped[line.rate] = grouped.get(line.rate, Money.zero(self.currency)) + line.net
        return grouped

    def vat_breakdown(self) -> dict[str, Money]:
        """VAT per rate name, in the order rates first appear."""
        # One percentage per rate instead of one per line: fewer roundings.
        return {rate.name: vat(net, rate) for rate, net in self._net_by_rate().items()}

    def vat_total(self) -> Money:
        return total(list(self.vat_breakdown().values()), self.currency)

    def total(self) -> Money:
        return self.subtotal() + self.vat_total()

    def render(self) -> str:
        rows = [f"{line.description:<20} {line.quantity:>3} x {line.unit_price}" for line in self.lines]
        rows.append(f"{'subtotal':<20} {self.subtotal()}")
        rows += [f"{'VAT ' + name:<20} {amount}" for name, amount in self.vat_breakdown().items()]
        rows.append(f"{'total':<20} {self.total()}")
        return "\n".join(rows)
