"""Promotion evaluation pipeline with stages, caps, and exclusivity."""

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

PricingResult = tuple[tuple[LineReceipt, ...], int, int, int, tuple[str, ...]]


def _eligible_indices(items: Sequence[CartItem], category: str | None) -> list[int]:
    return [i for i, it in enumerate(items) if category is None or it.category == category]


def _promo_key(promo: Promo) -> tuple[int, str]:
    return (promo.priority, promo.promo_id)


def _cap_amount(raw: int, cap: int | None) -> int:
    if cap is None:
        return raw
    return min(raw, cap)


def _apply_plan(items: Sequence[CartItem], promos: Sequence[Promo]) -> PricingResult:
    subtotals = [it.unit_price_cents * it.qty for it in items]
    line_discounts = [0 for _ in items]
    cart_discounts = [0 for _ in items]
    applied: list[str] = []

    raw_subtotal = sum(subtotals)

    stage1 = sorted(
        (p for p in promos if isinstance(p, (LinePercentPromo, BuyXGetYPromo))),
        key=_promo_key,
    )
    stage2 = sorted(
        (p for p in promos if isinstance(p, (CartPercentPromo, CartFixedPromo))),
        key=_promo_key,
    )

    for promo in stage1:
        eligible = _eligible_indices(items, promo.category)
        if not eligible:
            continue
        cap_left = promo.max_discount_cents
        d_total = 0
        if isinstance(promo, LinePercentPromo):
            for idx in eligible:
                rem = max(0, subtotals[idx] - line_discounts[idx])
                d = min(rem, percent_of(rem, promo.percent))
                if cap_left is not None:
                    d = min(d, cap_left)
                    cap_left -= d
                line_discounts[idx] += d
                d_total += d
        elif isinstance(promo, BuyXGetYPromo):
            units: list[tuple[int, int, int]] = []
            for idx in eligible:
                units.extend([(items[idx].unit_price_cents, idx, items[idx].unit_price_cents)] * items[idx].qty)
            group = promo.buy_qty + promo.free_qty
            free_count = (len(units) // group) * promo.free_qty if group > 0 else 0
            units.sort(key=lambda u: (u[0], u[1]))
            for price, idx, _orig in units[:free_count]:
                rem = max(0, subtotals[idx] - line_discounts[idx])
                d = min(rem, price)
                if cap_left is not None:
                    d = min(d, cap_left)
                    cap_left -= d
                line_discounts[idx] += d
                d_total += d
        if d_total > 0:
            applied.append(promo.promo_id)

    for promo in stage2:
        eligible = _eligible_indices(items, promo.category)
        if not eligible:
            continue
        rem_nets = [max(0, subtotals[i] - line_discounts[i] - cart_discounts[i]) for i in eligible]
        elig_rem = sum(rem_nets)
        if elig_rem < promo.min_subtotal_cents or elig_rem <= 0:
            continue
        if isinstance(promo, CartPercentPromo):
            raw_d = percent_of(elig_rem, promo.percent)
        else:
            raw_d = promo.amount_cents
        d = min(elig_rem, _cap_amount(raw_d, promo.max_discount_cents))
        if d <= 0:
            continue
        shares = allocate_largest_remainder(d, rem_nets)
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


def evaluate_promos(
    items: Sequence[CartItem],
    promos: Sequence[Promo],
) -> PricingResult:
    """Choose the best plan between stackable promos and each exclusive promo."""
    stackable = [p for p in promos if not p.exclusive]
    exclusives = sorted((p for p in promos if p.exclusive), key=_promo_key)

    best = _apply_plan(items, stackable)
    best_discount = best[2]

    for ex_promo in exclusives:
        candidate = _apply_plan(items, [ex_promo])
        if candidate[2] > best_discount:
            best = candidate
            best_discount = candidate[2]

    return best
