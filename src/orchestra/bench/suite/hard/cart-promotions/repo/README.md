# promocart

Shopping cart promotion engine with line discounts, cart discounts, exclusivity,
per-promotion caps, and cumulative partial returns.

## Public API

Exported from `promocart`:

- Exception: `PromotionError(ValueError)`.
- Models:
  - `CartItem(sku: str, category: str, unit_price_cents: int, qty: int)`
  - `LinePercentPromo(promo_id: str, percent: int | str | Decimal, category: str | None = None, priority: int = 0, exclusive: bool = False, max_discount_cents: int | None = None)`
  - `BuyXGetYPromo(promo_id: str, buy_qty: int, free_qty: int, category: str | None = None, priority: int = 0, exclusive: bool = False, max_discount_cents: int | None = None)`
  - `CartPercentPromo(promo_id: str, percent: int | str | Decimal, min_subtotal_cents: int = 0, category: str | None = None, priority: int = 0, exclusive: bool = False, max_discount_cents: int | None = None)`
  - `CartFixedPromo(promo_id: str, amount_cents: int, min_subtotal_cents: int = 0, category: str | None = None, priority: int = 0, exclusive: bool = False, max_discount_cents: int | None = None)`
  - `LineReceipt(sku, category, unit_price_cents, qty, subtotal_cents, line_discount_cents, cart_discount_cents, final_cents)`
  - `RefundResult(refund_cents, clawback_cents, remaining_total_cents)`
  - `Receipt`:
    - Attributes: `lines: tuple[LineReceipt, ...]`, `subtotal_cents: int`, `discount_cents: int`, `total_cents: int`, `applied_promos: tuple[str, ...]`.
    - Methods: `refund(returned: Mapping[str, int]) -> RefundResult`, `returned_qty(sku: str) -> int`.
- Engine: `Cart(promos: Sequence[Promo] = ())`:
  - `add(sku: str, category: str, unit_price_cents: int, qty: int = 1) -> None`
  - `checkout() -> Receipt`

## Rules

1. **Integer cents and rounding.** All monetary amounts are whole integer cents (`unit_price_cents > 0`, `qty > 0`, no `bool` or `float`). Percentage discounts round **half up** (away from zero) to the nearest cent using `Decimal`.
2. **Item merging.** Adding an existing `sku` with the same `category` and `unit_price_cents` increases its `qty` in place (preserving insertion order). Adding an existing `sku` with a different `category` or `unit_price_cents` raises `PromotionError`.
3. **Strict 3-stage pipeline.**
   - **Stage 1 (line promos):** `LinePercentPromo` and `BuyXGetYPromo` run in `(priority asc, promo_id asc)` order.
     - `LinePercentPromo` discounts each eligible line's current remaining net by `percent` (half up). If `max_discount_cents` is set, the promotion's total discount across all eligible lines is capped at `max_discount_cents` (applied line by line in insertion order).
     - `BuyXGetYPromo` groups all eligible units across eligible lines (sorted by `unit_price_cents asc`, then insertion order). For every complete group of `buy_qty + free_qty` units, `free_qty` units are discounted; the cheapest eligible units become free first, each capped at its remaining net and the promotion's `max_discount_cents`.
     - No line's net may drop below `0`.
   - **Stage 2 (cart promos):** `CartPercentPromo` and `CartFixedPromo` run in `(priority asc, promo_id asc)` order.
     - A cart promo's eligibility threshold `min_subtotal_cents` is checked against the **post-Stage-1 remaining net subtotal of its eligible lines** (lines in `category` if set, otherwise all lines).
     - `CartPercentPromo` computes `round_half_up(eligible_remaining_net * percent / 100)`, capped at `max_discount_cents` and at `eligible_remaining_net`.
     - `CartFixedPromo` computes `min(amount_cents, eligible_remaining_net)`, capped at `max_discount_cents`.
   - **Stage 3 (allocation):** Each applied cart promo's discount is allocated across its eligible lines proportionally to each line's **remaining net right before that promo** using the **largest remainder method**: each line receives `floor(discount * line_net / total_net)`, and leftover cents go one each to the lines with the largest remainders (ties favour earlier line insertion order). Each line's net is reduced immediately before the next cart promo runs.
   - `sum(line.final_cents) == receipt.total_cents` and `receipt.subtotal_cents - receipt.discount_cents == receipt.total_cents` always hold.
   - Only promotions that actually produce a discount `> 0` appear in `applied_promos`, ordered by stage then `(priority asc, promo_id asc)`.
4. **Exclusivity.**
   - Evaluate the **stackable plan** using all promotions with `exclusive=False`.
   - For each promotion with `exclusive=True`, evaluate an **exclusive plan** containing only that single promotion.
   - Compare total discount across the whole cart. Pick the plan with the largest total discount.
   - On a tie between the stackable plan and an exclusive plan, the stackable plan wins.
   - On a tie between two exclusive plans, the one with smaller `(priority, promo_id)` wins.
   - An exclusive promotion that produces `0` discount (for example, `min_subtotal_cents` not met post-Stage-1 or alone) never blocks stackable promotions.
5. **Partial returns and clawbacks.**
   - `receipt.refund(returned)` validates **atomically** before mutating receipt state: `returned` must be non-empty, every `sku` must exist on the receipt, every `qty` must be a positive `int` (not `bool`), and `returned_qty(sku) + qty <= original_qty`. Any violation raises `PromotionError` and leaves the receipt unchanged.
   - Pricing is re-computed from scratch on the remaining unreturned quantities using the exact same promotion list (including Stage 1, Stage 2, Stage 3, caps, and exclusivity).
   - Let `repriced_before` be the pricing of the remaining items before this return, `repriced_after` be the pricing after subtracting `returned`, and `refunded_before` be the sum of `refund_cents` of all earlier returns on this receipt.
   - `refund_cents = max(0, receipt.total_cents - refunded_before - repriced_after.total_cents)`: the customer never gets back more than was paid.
   - `returned_allocated_cents` is the sum over returned `(sku, qty)` of `round_half_up(line_before.final_cents * qty / line_before.qty)`, with `line_before` taken from `repriced_before`.
   - `clawback_cents = max(0, returned_allocated_cents - refund_cents)`.
   - `remaining_total_cents = repriced_after.total_cents`.
   - Sequential partial returns are cumulative: once every item has been returned, the sum of all `refund_cents` equals `receipt.total_cents` exactly and `remaining_total_cents == 0`.
