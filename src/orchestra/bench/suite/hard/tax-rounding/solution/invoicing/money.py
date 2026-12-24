"""Exact minor-unit money values and rounding helpers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation

from invoicing.currency import get_currency


class CurrencyMismatch(ValueError):
    """Raised when combining Money values of different currencies."""

    def __init__(self, left: str, right: str) -> None:
        super().__init__(f"cannot combine {left} with {right}")
        self.left = left
        self.right = right


def scale_to_cents(value: Decimal) -> int:
    """Legacy helper that converts a major-unit Decimal to 2-decimal cents using ROUND_HALF_UP.

    WARNING: Hardcodes 2 decimal places and ROUND_HALF_UP; intended only for legacy
    USD/EUR imports. Do NOT use for general multi-currency calculations (README.md).
    """
    scaled = (value * Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return int(scaled)


def round_decimal(value: Decimal, currency: str) -> int:
    """Convert a major-unit Decimal amount to integer minor units (README.md rule 1)."""
    spec = get_currency(currency)
    scaled = (value * (Decimal(10) ** spec.decimals)).quantize(
        Decimal(1), rounding=ROUND_HALF_EVEN
    )
    return int(scaled)


def allocate_largest_remainder(total_minor: int, weights: Sequence[int]) -> list[int]:
    """Allocate non-negative ``total_minor`` across ``weights`` (README.md rule 2)."""
    weights = list(weights)
    weight_sum = sum(weights)
    if weight_sum == 0 or total_minor == 0:
        return [0 for _ in weights]
    floors = [(total_minor * w) // weight_sum for w in weights]
    remainders = [(total_minor * w) % weight_sum for w in weights]
    leftover = total_minor - sum(floors)
    for index in sorted(range(len(weights)), key=lambda i: (-remainders[i], i))[:leftover]:
        floors[index] += 1
    return floors


@dataclass(frozen=True, order=True)
class Money:
    minor: int
    currency: str = "USD"

    def __post_init__(self) -> None:
        get_currency(self.currency)

    @classmethod
    def zero(cls, currency: str = "USD") -> Money:
        return cls(0, currency)

    @classmethod
    def parse(cls, text: str, currency: str = "USD") -> Money:
        spec = get_currency(currency)
        try:
            value = Decimal(text.strip())
        except InvalidOperation as exc:
            raise ValueError(f"invalid amount: {text!r}") from exc
        quant = Decimal(1).scaleb(-spec.decimals)
        if value != value.quantize(quant):
            raise ValueError(f"too many decimals for {currency}: {text!r}")
        return cls(int(value.scaleb(spec.decimals)), currency)

    def format(self) -> str:
        spec = get_currency(self.currency)
        sign = "-" if self.minor < 0 else ""
        if spec.decimals == 0:
            return f"{sign}{abs(self.minor)} {self.currency}"
        factor = 10**spec.decimals
        whole, frac = divmod(abs(self.minor), factor)
        return f"{sign}{whole}.{frac:0{spec.decimals}d} {self.currency}"

    def _check_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise CurrencyMismatch(self.currency, other.currency)

    def __add__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_currency(other)
        return Money(self.minor + other.minor, self.currency)

    def __sub__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_currency(other)
        return Money(self.minor - other.minor, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.minor, self.currency)

    def __str__(self) -> str:
        return self.format()
