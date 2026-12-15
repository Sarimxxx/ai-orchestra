"""Splitting bills between people (README rules 4-6)."""

from __future__ import annotations

from collections.abc import Mapping

from ledger.invoice import Invoice
from ledger.money import Money, allocate


def split_bill(invoice: Invoice, people: Mapping[str, int]) -> dict[str, Money]:
    """The invoice total split by each person's weight, in the mapping's order."""
    names = list(people)
    shares = allocate(invoice.total(), [people[name] for name in names])
    return dict(zip(names, shares, strict=True))


def split_evenly(amount: Money, parts: int) -> list[Money]:
    """``amount`` split into ``parts`` equal shares (equal weights)."""
    if parts <= 0:
        raise ValueError("parts must be positive")
    share = amount.cents // parts
    return [Money(share, amount.currency) for _ in range(parts)]
