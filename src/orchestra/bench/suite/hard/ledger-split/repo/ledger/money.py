"""Money as whole cents (README rule 1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from ledger.errors import CurrencyMismatch

CENT = Decimal("0.01")


@dataclass(frozen=True, order=True)
class Money:
    cents: int
    currency: str = "USD"

    @classmethod
    def parse(cls, text: str, currency: str = "USD") -> Money:
        """``"12.30"`` -> 1230 cents. More than two decimals is an error."""
        try:
            value = Decimal(text.strip())
        except InvalidOperation as exc:
            raise ValueError(f"not an amount: {text!r}") from exc
        if value != value.quantize(CENT):
            raise ValueError(f"more than two decimals: {text!r}")
        return cls(int(value * 100), currency)

    @classmethod
    def zero(cls, currency: str = "USD") -> Money:
        return cls(0, currency)

    def __str__(self) -> str:
        sign = "-" if self.cents < 0 else ""
        whole, part = divmod(abs(self.cents), 100)
        return f"{sign}{whole}.{part:02d} {self.currency}"

    def _same(self, other: Money) -> None:
        if self.currency != other.currency:
            raise CurrencyMismatch(self.currency, other.currency)

    def __add__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._same(other)
        return Money(self.cents + other.cents, self.currency)

    def __sub__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._same(other)
        return Money(self.cents - other.cents, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.cents, self.currency)

    def times(self, quantity: int) -> Money:
        return Money(self.cents * quantity, self.currency)

    def percent(self, rate: Decimal | str | int) -> Money:
        """``rate`` percent of this amount, rounded to the cent (README rule 2)."""
        exact = Decimal(self.cents) * Decimal(str(rate)) / 100
        return Money(round(exact), self.currency)


def total(amounts: Sequence[Money], currency: str = "USD") -> Money:
    result = Money.zero(currency)
    for amount in amounts:
        result = result + amount
    return result


def allocate(amount: Money, weights: Sequence[int]) -> list[Money]:
    """Split ``amount`` in proportion to ``weights`` (README rules 4-6)."""
    weight_sum = sum(weights)
    return [Money(round(amount.cents * w / weight_sum), amount.currency) for w in weights]
