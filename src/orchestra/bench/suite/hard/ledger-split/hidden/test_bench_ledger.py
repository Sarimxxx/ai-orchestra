import pytest

from ledger import (
    REDUCED,
    STANDARD,
    ZERO,
    Invoice,
    Money,
    allocate,
    split_bill,
    split_evenly,
)


def cents(values):
    return [m.cents for m in values]


def test_percent_rounds_half_up_away_from_zero():
    assert Money(105).percent("10") == Money(11)
    assert Money(-105).percent("10") == Money(-11)
    assert Money(125).percent("2") == Money(3)
    assert Money(124).percent("2") == Money(2)


def test_allocate_largest_remainder():
    assert cents(allocate(Money(100), [1, 1, 1])) == [34, 33, 33]
    assert cents(allocate(Money(100), [1, 2])) == [33, 67]
    assert cents(allocate(Money(2), [1, 1, 1])) == [1, 1, 0]
    assert cents(allocate(Money(10), [0, 1, 0])) == [0, 10, 0]


@pytest.mark.parametrize("amount", [1, 7, 99, 100, 1001, 99999])
@pytest.mark.parametrize("weights", [[1, 1, 1], [3, 7], [1, 2, 3, 4], [5], [2, 2, 1, 1, 1]])
def test_shares_always_add_up(amount, weights):
    shares = allocate(Money(amount, "EUR"), weights)
    assert sum(cents(shares)) == amount
    assert {m.currency for m in shares} == {"EUR"}


def test_negative_amount_is_split_like_its_absolute_value():
    assert cents(allocate(Money(-100), [1, 1, 1])) == [-34, -33, -33]
    assert cents(allocate(Money(-100), [1, 2])) == [-33, -67]


def test_bad_weights():
    with pytest.raises(ValueError):
        allocate(Money(100), [0, 0])
    with pytest.raises(ValueError):
        allocate(Money(100), [])
    with pytest.raises(ValueError):
        allocate(Money(100), [2, -1])


def test_split_evenly_follows_the_same_rules():
    assert cents(split_evenly(Money(100), 3)) == [34, 33, 33]
    assert cents(split_evenly(Money(-5), 2)) == [-3, -2]
    assert sum(cents(split_evenly(Money(1001), 7))) == 1001
    with pytest.raises(ValueError):
        split_evenly(Money(100), 0)


def make_invoice():
    invoice = Invoice()
    invoice.add("sticker", Money(105), 1, REDUCED)  # VAT 10.5 -> 11
    invoice.add("stamp", Money(105), 1, REDUCED)  # VAT 10.5 -> 11
    invoice.add("cable", Money(333), 1, STANDARD)  # VAT 66.6 -> 67
    invoice.add("cable", Money(333), 1, STANDARD)  # VAT 66.6 -> 67
    invoice.add("bread", Money(250), 2, ZERO)
    return invoice


def test_invoice_vat_is_the_sum_of_line_vat():
    invoice = make_invoice()
    assert [line.vat.cents for line in invoice.lines] == [11, 11, 67, 67, 0]
    assert invoice.vat_breakdown() == {
        "reduced": Money(22),
        "standard": Money(134),
        "zero": Money(0),
    }
    assert list(invoice.vat_breakdown()) == ["reduced", "standard", "zero"]
    assert invoice.vat_total() == Money(156)
    assert invoice.total() == Money(1376 + 156)
    assert invoice.total() == Money(sum(line.gross.cents for line in invoice.lines))


def test_split_bill_adds_up_to_the_invoice_total():
    invoice = make_invoice()
    shares = split_bill(invoice, {"ann": 1, "bob": 1, "cid": 1})
    assert list(shares) == ["ann", "bob", "cid"]
    assert sum(m.cents for m in shares.values()) == invoice.total().cents
    assert [m.cents for m in shares.values()] == [511, 511, 510]
