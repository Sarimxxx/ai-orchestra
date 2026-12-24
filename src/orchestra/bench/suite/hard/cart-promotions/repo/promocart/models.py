"""Data models for items, promotions, receipts, and refunds."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from promocart.errors import PromotionError


@dataclass(frozen=True)
class CartItem:
    """A cart line item."""

    sku: str
    category: str
    unit_price_cents: int
    qty: int


@dataclass(frozen=True)
class LinePercentPromo:
    """Percentage discount applied per eligible line."""

    promo_id: str
    percent: int | str | Decimal
    category: str | None = None
    priority: int = 0
    exclusive: bool = False
    max_discount_cents: int | None = None


@dataclass(frozen=True)
class BuyXGetYPromo:
    """Buy X units, get Y cheapest eligible units free."""

    promo_id: str
    buy_qty: int
    free_qty: int
    category: str | None = None
    priority: int = 0
    exclusive: bool = False
    max_discount_cents: int | None = None


@dataclass(frozen=True)
class CartPercentPromo:
    """Percentage discount applied to eligible cart subtotal."""

    promo_id: str
    percent: int | str | Decimal
    min_subtotal_cents: int = 0
    category: str | None = None
    priority: int = 0
    exclusive: bool = False
    max_discount_cents: int | None = None


@dataclass(frozen=True)
class CartFixedPromo:
    """Fixed cent discount applied to eligible cart subtotal."""

    promo_id: str
    amount_cents: int
    min_subtotal_cents: int = 0
    category: str | None = None
    priority: int = 0
    exclusive: bool = False
    max_discount_cents: int | None = None


Promo = LinePercentPromo | BuyXGetYPromo | CartPercentPromo | CartFixedPromo


@dataclass(frozen=True)
class LineReceipt:
    """Pricing breakdown for one line item."""

    sku: str
    category: str
    unit_price_cents: int
    qty: int
    subtotal_cents: int
    line_discount_cents: int
    cart_discount_cents: int
    final_cents: int


@dataclass(frozen=True)
class RefundResult:
    """Outcome of a partial or full return."""

    refund_cents: int
    clawback_cents: int
    remaining_total_cents: int


@dataclass
class Receipt:
    """Receipt returned by checkout with cumulative partial return support."""

    lines: tuple[LineReceipt, ...]
    subtotal_cents: int
    discount_cents: int
    total_cents: int
    applied_promos: tuple[str, ...]
    _items: tuple[CartItem, ...] = field(default=(), repr=False)
    _promos: tuple[Promo, ...] = field(default=(), repr=False)
    _returned: dict[str, int] = field(default_factory=dict, repr=False)

    def returned_qty(self, sku: str) -> int:
        """Total units of ``sku`` returned so far."""
        return self._returned.get(sku, 0)

    def refund(self, returned: Mapping[str, int]) -> RefundResult:
        """Return quantities of SKUs."""
        if not returned:
            raise PromotionError("return mapping must not be empty")
        by_sku = {line.sku: line for line in self.lines}
        for sku, qty in returned.items():
            if sku not in by_sku:
                raise PromotionError(f"unknown sku: {sku!r}")
            if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
                raise PromotionError(f"invalid return qty for {sku!r}: {qty!r}")
            if self._returned.get(sku, 0) + qty > by_sku[sku].qty:
                raise PromotionError(f"return qty exceeds purchased qty for {sku!r}")

        refund_cents = 0
        for sku, qty in returned.items():
            line = by_sku[sku]
            refund_cents += (line.final_cents * qty) // line.qty
            self._returned[sku] = self._returned.get(sku, 0) + qty

        returned_value = sum(
            (by_sku[sku].final_cents * self._returned.get(sku, 0)) // by_sku[sku].qty
            for sku in by_sku
        )
        return RefundResult(
            refund_cents=refund_cents,
            clawback_cents=0,
            remaining_total_cents=max(0, self.total_cents - returned_value),
        )
