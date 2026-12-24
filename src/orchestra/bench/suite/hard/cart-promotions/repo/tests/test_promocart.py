from promocart import (
    Cart,
    CartFixedPromo,
    LinePercentPromo,
    PromotionError,
)
import pytest


def test_single_line_percent_promo():
    cart = Cart([LinePercentPromo("p10", 10, category="books")])
    cart.add("b1", "books", 1000, qty=2)
    cart.add("m1", "music", 500, qty=1)
    receipt = cart.checkout()
    assert receipt.subtotal_cents == 2500
    assert receipt.discount_cents == 200
    assert receipt.total_cents == 2300
    assert receipt.applied_promos == ("p10",)


def test_fixed_cart_promo_exact_division():
    cart = Cart([CartFixedPromo("c10", 1000)])
    cart.add("a", "cat", 1000, qty=1)
    cart.add("b", "cat", 1000, qty=1)
    receipt = cart.checkout()
    assert receipt.total_cents == 1000
    assert [line.final_cents for line in receipt.lines] == [500, 500]


def test_cart_rejects_bad_item():
    cart = Cart()
    with pytest.raises(PromotionError):
        cart.add("a", "cat", 0, qty=1)
    cart.add("a", "cat", 100, qty=1)
    with pytest.raises(PromotionError):
        cart.add("a", "other", 100, qty=1)
