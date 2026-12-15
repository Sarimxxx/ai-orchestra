from inventory import Stock


def test_add_and_quantity():
    stock = Stock()
    stock.add("apple", 3)
    stock.add("apple", 2)
    assert stock.quantity("apple") == 5
    assert stock.total_units() == 5
