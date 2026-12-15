import pytest

from ledger import REDUCED, STANDARD, CurrencyMismatch, Invoice, Money, allocate, split_evenly


def test_parse_and_format():
    assert Money.parse("12.30") == Money(1230)
    assert str(Money(-5)) == "-0.05 USD"
    with pytest.raises(ValueError, match="decimals"):
        Money.parse("1.001")


def test_currency_mismatch():
    with pytest.raises(CurrencyMismatch):
        Money(1, "USD") + Money(1, "EUR")


def test_simple_invoice():
    invoice = Invoice()
    invoice.add("book", Money(1000), 2, REDUCED)
    invoice.add("pen", Money(250), 4, STANDARD)
    assert invoice.subtotal() == Money(3000)
    assert invoice.vat_breakdown() == {"reduced": Money(200), "standard": Money(200)}
    assert invoice.total() == Money(3400)


def test_even_split():
    assert allocate(Money(100), [1, 1]) == [Money(50), Money(50)]
    assert split_evenly(Money(90), 3) == [Money(30)] * 3
