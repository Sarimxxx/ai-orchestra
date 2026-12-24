"""Promotion evaluation pipeline."""

from __future__ import annotations

from collections.abc import Sequence

from promocart.models import (
    BuyXGetYPromo,
    CartFixedPromo,
    CartItem,
    CartPercentPromo,
    LinePercentPromo,
    LineReceipt,
    Promo,
)
from promocart.money import allocate_largest_remainder, percent_of


def _eligible_indices(items: Sequence[CartItem], category: str | None) -> list[int]:
    return [i for i, it in enumerate(items) if category is None or it.category == category]


def evaluate_promos(
    items: Sequence[CartItem],
    promos: Sequence[Promo],
) -> tuple[tuple[LineReceipt, ...], int, int, int, tuple[str, ...]]:
    """Compute line receipts, subtotal, discount, total, and applied promo IDs."""
    subtotals = [it.unit_price_cents * it.qty for it in items]
    line_discounts = [0 for _ in items]
    cart_discounts = [0 for _ in items]
    applied: list[str] = []

    raw_subtotal = sum(subtotals)

    for promo in promos:
        eligible = _eligible_indices(items, promo.category)
        if not eligible:
            continue
        if isinstance(promo, LinePercentPromo):
            d_total = 0
            for idx in eligible:
                rem = max(0, subtotals[idx] - line_discounts[idx])
                d = min(rem, percent_of(rem, promo.percent))
                line_discounts[idx] += d
                d_total += d
            if d_total > 0:
                applied.append(promo.promo_id)
        elif isinstance(promo, BuyXGetYPromo):
            units: list[tuple[int, int]] = []
            for idx in eligible:
                units.extend([(items[idx].unit_price_cents, idx)] * items[idx].qty)
            group = promo.buy_qty + promo.free_qty
            free_count = (len(units) // group) * promo.free_qty if group > 0 else 0
            units.sort(key=lambda u: u[0])
            d_total = 0
            for price, idx in units[:free_count]:
                rem = max(0, subtotals[idx] - line_discounts[idx])
                d = min(rem, price)
                line_discounts[idx] += d
                d_total += d
            if d_total > 0:
                applied.append(promo.promo_id)
        elif isinstance(promo, CartPercentPromo):
            elig_sub = sum(subtotals[i] for i in eligible)
            if elig_sub >= promo.min_subtotal_cents:
                d = min(elig_sub, percent_of(elig_sub, promo.percent))
                shares = allocate_largest_remainder(d, [subtotals[i] for i in eligible])
                for idx, share in zip(eligible, shares, strict=True):
                    cart_discounts[idx] += share
                if sum(shares) > 0:
                    applied.append(promo.promo_id)
        elif isinstance(promo, CartFixedPromo):
            elig_sub = sum(subtotals[i] for i in eligible)
            if elig_sub >= promo.min_subtotal_cents:
                d = min(elig_sub, promo.amount_cents)
                shares = allocate_largest_remainder(d, [subtotals[i] for i in eligible])
                for idx, share in zip(eligible, shares, strict=True):
                    cart_discounts[idx] += share
                if sum(shares) > 0:
                    applied.append(promo.promo_id)

    lines: list[LineReceipt] = []
    for i, it in enumerate(items):
        final = max(0, subtotals[i] - line_discounts[i] - cart_discounts[i])
        lines.append(
            LineReceipt(
                sku=it.sku,
                category=it.category,
                unit_price_cents=it.unit_price_cents,
                qty=it.qty,
                subtotal_cents=subtotals[i],
                line_discount_cents=line_discounts[i],
                cart_discount_cents=cart_discounts[i],
                final_cents=final,
            )
        )
    total = sum(line.final_cents for line in lines)
    discount = raw_subtotal - total
    return tuple(lines), raw_subtotal, discount, total, tuple(applied)
