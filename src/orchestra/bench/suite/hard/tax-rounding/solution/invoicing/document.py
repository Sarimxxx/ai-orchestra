"""Invoice document, discounts, tax breakdown, and FX conversion."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal

from invoicing.currency import get_currency
from invoicing.money import CurrencyMismatch, Money, allocate_largest_remainder, round_decimal
from invoicing.rates import TaxRate, compute_tax_minor

_VALID_MODES = ("line", "summary")


@dataclass(frozen=True)
class Line:
    sku: str
    unit_price: Money
    quantity: int
    rate: TaxRate

    @property
    def net(self) -> Money:
        return Money(self.unit_price.minor * self.quantity, self.unit_price.currency)


@dataclass
class Invoice:
    currency: str = "USD"
    tax_mode: str = "line"
    discount_percent: Decimal = Decimal("0")
    lines: list[Line] = field(default_factory=list)

    def __post_init__(self) -> None:
        get_currency(self.currency)
        if self.tax_mode not in _VALID_MODES:
            raise ValueError(f"invalid tax_mode: {self.tax_mode!r}")

    def add(self, sku: str, unit_price: Money, quantity: int, rate: TaxRate) -> Line:
        if unit_price.currency != self.currency:
            raise CurrencyMismatch(self.currency, unit_price.currency)
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        if any(line.sku == sku for line in self.lines):
            raise ValueError(f"duplicate sku: {sku!r}")
        line = Line(sku=sku, unit_price=unit_price, quantity=quantity, rate=rate)
        self.lines.append(line)
        return line

    def subtotal(self) -> Money:
        return Money(sum(line.net.minor for line in self.lines), self.currency)

    def discount_total(self) -> Money:
        raw = Decimal(self.subtotal().minor) * self.discount_percent / Decimal(100)
        return Money(int(raw.quantize(Decimal(1), rounding=ROUND_HALF_EVEN)), self.currency)

    def line_discounts(self) -> dict[str, Money]:
        shares = allocate_largest_remainder(
            self.discount_total().minor, [line.net.minor for line in self.lines]
        )
        return {
            line.sku: Money(share, self.currency)
            for line, share in zip(self.lines, shares, strict=True)
        }

    def tax_breakdown(self) -> dict[str, Money]:
        discounts = self.line_discounts()
        if self.tax_mode == "line":
            grouped: dict[str, int] = {}
            for line in self.lines:
                taxable = line.net.minor - discounts[line.sku].minor
                grouped[line.rate.code] = grouped.get(line.rate.code, 0) + compute_tax_minor(
                    taxable, line.rate
                )
            return {code: Money(amount, self.currency) for code, amount in grouped.items()}

        taxable_by_code: dict[str, int] = {}
        rate_by_code: dict[str, TaxRate] = {}
        for line in self.lines:
            taxable = line.net.minor - discounts[line.sku].minor
            taxable_by_code[line.rate.code] = taxable_by_code.get(line.rate.code, 0) + taxable
            rate_by_code.setdefault(line.rate.code, line.rate)
        return {
            code: Money(compute_tax_minor(amount, rate_by_code[code]), self.currency)
            for code, amount in taxable_by_code.items()
        }

    def tax_total(self) -> Money:
        return Money(sum(m.minor for m in self.tax_breakdown().values()), self.currency)

    def grand_total(self) -> Money:
        return self.subtotal() - self.discount_total() + self.tax_total()

    def convert(self, target_currency: str, fx_rate: Decimal) -> Invoice:
        if fx_rate <= 0:
            raise ValueError("fx_rate must be positive")
        src = get_currency(self.currency)
        get_currency(target_currency)
        converted = Invoice(
            currency=target_currency,
            tax_mode=self.tax_mode,
            discount_percent=self.discount_percent,
        )
        factor = Decimal(10) ** src.decimals
        for line in self.lines:
            major = Decimal(line.unit_price.minor) / factor * fx_rate
            target_price = Money(round_decimal(major, target_currency), target_currency)
            converted.add(line.sku, target_price, line.quantity, line.rate)
        return converted
