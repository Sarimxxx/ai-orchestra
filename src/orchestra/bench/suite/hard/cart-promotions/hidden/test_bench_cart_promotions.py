import pytest

from promocart import (
    BuyXGetYPromo,
    Cart,
    CartFixedPromo,
    CartPercentPromo,
    LinePercentPromo,
    PromotionError,
)


# README.md: "A cart promo's eligibility threshold min_subtotal_cents is checked against the post-Stage-1 remaining net subtotal of its eligible lines"
def test_cart_promo_min_subtotal_checked_after_line_promo():
    promos = [
        CartFixedPromo("cart20", 2000, min_subtotal_cents=9000, priority=1),
        LinePercentPromo("line20", 20, priority=5),
    ]
    cart = Cart(promos)
    cart.add("item", "gen", 10000, qty=1)
    receipt = cart.checkout()
    # Stage 1 drops item from 10000 to 8000, below 9000 threshold.
    assert receipt.discount_cents == 2000
    assert receipt.total_cents == 8000
    assert receipt.applied_promos == ("line20",)


# README.md: "Each applied cart promo's discount is allocated across its eligible lines proportionally to each line's remaining net right before that promo using the largest remainder method"
def test_largest_remainder_allocation_conserves_every_cent():
    cart = Cart([CartFixedPromo("c100", 100)])
    cart.add("a", "gen", 1000, qty=1)
    cart.add("b", "gen", 1000, qty=1)
    cart.add("c", "gen", 1000, qty=1)
    receipt = cart.checkout()
    assert [line.cart_discount_cents for line in receipt.lines] == [34, 33, 33]
    assert sum(line.final_cents for line in receipt.lines) == receipt.total_cents == 2900


# README.md: "ties favour earlier line insertion order"
def test_largest_remainder_tie_breaks_by_insertion_order():
    cart = Cart([CartFixedPromo("c2", 2)])
    cart.add("first", "gen", 500, qty=1)
    cart.add("second", "gen", 500, qty=1)
    cart.add("third", "gen", 500, qty=1)
    receipt = cart.checkout()
    assert [line.cart_discount_cents for line in receipt.lines] == [1, 1, 0]


# README.md: "LinePercentPromo discounts each eligible line's current remaining net by percent (half up). If max_discount_cents is set, the promotion's total discount across all eligible lines is capped at max_discount_cents (applied line by line in insertion order)."
def test_line_percent_promo_respects_max_discount_cap():
    cart = Cart([LinePercentPromo("lp50", 50, max_discount_cents=700)])
    cart.add("a", "gen", 1000, qty=1)
    cart.add("b", "gen", 1000, qty=1)
    receipt = cart.checkout()
    assert [line.line_discount_cents for line in receipt.lines] == [500, 200]
    assert receipt.discount_cents == 700


# README.md: "Compare total discount across the whole cart. Pick the plan with the largest total discount."
def test_exclusive_wins_when_larger_than_stackable():
    promos = [
        LinePercentPromo("s10", 10, priority=1),
        CartFixedPromo("s5", 500, priority=2),
        CartPercentPromo("ex30", 30, exclusive=True, priority=10),
    ]
    cart = Cart(promos)
    cart.add("a", "gen", 10000, qty=1)
    receipt = cart.checkout()
    assert receipt.discount_cents == 3000
    assert receipt.applied_promos == ("ex30",)


# README.md: "On a tie between the stackable plan and an exclusive plan, the stackable plan wins."
def test_stackable_wins_on_tie_with_exclusive():
    promos = [
        LinePercentPromo("s10", 10, priority=1),
        CartFixedPromo("s1000", 1000, priority=2),
        CartPercentPromo("ex20", 20, exclusive=True, priority=1),
    ]
    cart = Cart(promos)
    cart.add("a", "gen", 10000, qty=1)
    receipt = cart.checkout()
    assert receipt.discount_cents == 2000
    assert receipt.applied_promos == ("s10", "s1000")


# README.md: "An exclusive promotion that produces 0 discount (for example, min_subtotal_cents not met post-Stage-1 or alone) never blocks stackable promotions."
def test_ineligible_exclusive_does_not_block_stackable():
    promos = [
        LinePercentPromo("s10", 10),
        CartPercentPromo("ex50", 50, min_subtotal_cents=50000, exclusive=True),
    ]
    cart = Cart(promos)
    cart.add("a", "gen", 1000, qty=1)
    receipt = cart.checkout()
    assert receipt.discount_cents == 100
    assert receipt.applied_promos == ("s10",)


# README.md: "BuyXGetYPromo groups all eligible units across eligible lines (sorted by unit_price_cents asc, then insertion order). For every complete group of buy_qty + free_qty units, free_qty units are discounted; the cheapest eligible units become free first"
def test_buy_x_get_y_discounts_cheapest_across_lines():
    cart = Cart([BuyXGetYPromo("b2g1", buy_qty=2, free_qty=1, category="tea")])
    cart.add("expensive", "tea", 1000, qty=2)
    cart.add("cheap", "tea", 400, qty=1)
    receipt = cart.checkout()
    assert receipt.discount_cents == 400
    assert receipt.total_cents == 2000


# README.md: "refund_cents = max(0, receipt.total_cents - refunded_before - repriced_after.total_cents)"
def test_partial_return_triggers_min_subtotal_clawback():
    cart = Cart([CartFixedPromo("c20", 2000, min_subtotal_cents=10000)])
    cart.add("a", "gen", 6000, qty=1)
    cart.add("b", "gen", 6000, qty=1)
    receipt = cart.checkout()
    assert receipt.total_cents == 10000

    res1 = receipt.refund({"a": 1})
    assert res1.refund_cents == 4000
    assert res1.clawback_cents == 1000
    assert res1.remaining_total_cents == 6000

    res2 = receipt.refund({"b": 1})
    assert res2.refund_cents == 6000
    assert res2.clawback_cents == 0
    assert res2.remaining_total_cents == 0
    assert res1.refund_cents + res2.refund_cents == receipt.total_cents


# README.md: "Sequential partial returns are cumulative: once every item has been returned, the sum of all refund_cents equals receipt.total_cents exactly and remaining_total_cents == 0."
def test_buy_x_get_y_sequential_returns_conserve_total():
    cart = Cart([BuyXGetYPromo("b2g1", buy_qty=2, free_qty=1)])
    cart.add("x", "gen", 1000, qty=3)
    receipt = cart.checkout()
    assert receipt.total_cents == 2000

    r1 = receipt.refund({"x": 1})
    assert r1.refund_cents == 0
    assert r1.remaining_total_cents == 2000
    r2 = receipt.refund({"x": 1})
    assert r2.refund_cents == 1000
    assert r2.remaining_total_cents == 1000
    r3 = receipt.refund({"x": 1})
    assert r3.refund_cents == 1000
    assert r3.remaining_total_cents == 0
    assert r1.refund_cents + r2.refund_cents + r3.refund_cents == receipt.total_cents


# README.md: "the customer never gets back more than was paid." / "the sum of all refund_cents equals receipt.total_cents exactly"
def test_a_lost_discount_is_made_up_by_later_returns():
    cart = Cart([CartFixedPromo("c5", 500, min_subtotal_cents=1000)])
    cart.add("small", "gen", 100, qty=1)
    cart.add("big", "gen", 900, qty=1)
    receipt = cart.checkout()
    assert receipt.total_cents == 500

    r1 = receipt.refund({"small": 1})
    assert (r1.refund_cents, r1.remaining_total_cents) == (0, 900)
    r2 = receipt.refund({"big": 1})
    assert (r2.refund_cents, r2.remaining_total_cents) == (500, 0)


# README.md: "receipt.refund(returned) validates atomically before mutating receipt state"
def test_invalid_return_is_atomic():
    cart = Cart([CartFixedPromo("c100", 100)])
    cart.add("a", "gen", 1000, qty=2)
    cart.add("b", "gen", 1000, qty=1)
    receipt = cart.checkout()
    with pytest.raises(PromotionError):
        receipt.refund({"a": 1, "b": 2})
    assert receipt.returned_qty("a") == 0
    assert receipt.returned_qty("b") == 0
    with pytest.raises(PromotionError):
        receipt.refund({"a": True})
    assert receipt.returned_qty("a") == 0
