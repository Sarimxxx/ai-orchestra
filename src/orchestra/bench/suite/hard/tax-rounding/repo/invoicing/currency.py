"""Currency metadata and minor-unit precision."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CurrencySpec:
    code: str
    decimals: int


CURRENCIES: dict[str, CurrencySpec] = {
    "JPY": CurrencySpec("JPY", 0),
    "USD": CurrencySpec("USD", 2),
    "EUR": CurrencySpec("EUR", 2),
    "KWD": CurrencySpec("KWD", 3),
    "BHD": CurrencySpec("BHD", 3),
}


def get_currency(code: str) -> CurrencySpec:
    """Look up currency precision spec by ISO code."""
    try:
        return CURRENCIES[code]
    except KeyError:
        raise ValueError(f"unknown currency: {code!r}") from None
