import pytest

from inventory import InsufficientStock, Stock


def make():
    stock = Stock()
    stock.add("apple", 5)
    stock.add("pear", 2)
    return stock


def test_overdraw_raises_and_keeps_stock():
    stock = make()
    with pytest.raises(InsufficientStock) as info:
        stock.remove("apple", 6)
    assert isinstance(info.value, ValueError)
    assert (info.value.sku, info.value.requested, info.value.available) == ("apple", 6, 5)
    assert stock.quantity("apple") == 5


def test_unknown_sku_has_nothing_available():
    stock = make()
    with pytest.raises(InsufficientStock) as info:
        stock.remove("plum", 1)
    assert info.value.available == 0
    assert stock.quantity("plum") == 0
    assert stock.total_units() == 7


def test_exact_removal_reaches_zero():
    stock = make()
    stock.remove("pear", 2)
    assert stock.quantity("pear") == 0


def test_remove_many_is_all_or_nothing():
    stock = make()
    with pytest.raises(InsufficientStock) as info:
        stock.remove_many({"apple": 1, "pear": 3, "plum": 1})
    assert info.value.sku == "pear"
    assert stock.quantity("apple") == 5
    assert stock.quantity("pear") == 2


def test_remove_many_success():
    stock = make()
    stock.remove_many({"apple": 2, "pear": 2})
    assert stock.total_units() == 3
