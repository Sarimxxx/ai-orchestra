"""Shopping cart builder."""

from __future__ import annotations

from collections.abc import Sequence

from promocart.errors import PromotionError
from promocart.models import CartItem, Promo, Receipt
from promocart.rules import evaluate_promos


class Cart:
    """Collects line items and produces a priced Receipt at checkout."""

    def __init__(self, promos: Sequence[Promo] = ()) -> None:
        self._promos: tuple[Promo, ...] = tuple(promos)
        self._items: dict[str, CartItem] = {}

    def add(self, sku: str, category: str, unit_price_cents: int, qty: int = 1) -> None:
        if isinstance(unit_price_cents, bool) or not isinstance(unit_price_cents, int) or unit_price_cents <= 0:
            raise PromotionError("unit_price_cents must be a positive int")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
            raise PromotionError("qty must be a positive int")
        existing = self._items.get(sku)
        if existing is not None:
            if existing.category != category or existing.unit_price_cents != unit_price_cents:
                raise PromotionError(f"conflicting item definition for sku {sku!r}")
            self._items[sku] = CartItem(
                sku=sku,
                category=category,
                unit_price_cents=unit_price_cents,
                qty=existing.qty + qty,
            )
        else:
            self._items[sku] = CartItem(
                sku=sku,
                category=category,
                unit_price_cents=unit_price_cents,
                qty=qty,
            )

    def checkout(self) -> Receipt:
        items = tuple(self._items.values())
        lines, subtotal, discount, total, applied = evaluate_promos(items, self._promos)
        return Receipt(
            lines=lines,
            subtotal_cents=subtotal,
            discount_cents=discount,
            total_cents=total,
            applied_promos=applied,
            _items=items,
            _promos=self._promos,
        )
