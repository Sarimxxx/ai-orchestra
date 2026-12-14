import pytest

from billing.invoice import invoice_total
from billing.money import split, to_cents


@pytest.mark.parametrize(
    ("text", "cents"), [("0.29", 29), ("19.99", 1999), ("5", 500), ("5.5", 550), ("0.07", 7)]
)
def test_to_cents(text, cents):
    assert to_cents(text) == cents


@pytest.mark.parametrize("text", ["1.234", "abc", ""])
def test_to_cents_rejects(text):
    with pytest.raises(ValueError):
        to_cents(text)


def test_split():
    assert split(100, 3) == [34, 33, 33]
    assert split(5, 5) == [1, 1, 1, 1, 1]
    assert split(7, 2) == [4, 3]
    assert sum(split(1001, 7)) == 1001


def test_split_rejects():
    with pytest.raises(ValueError):
        split(5, 0)


def test_invoice_total():
    assert invoice_total([("0.10", 3)], 0) == 30
    assert invoice_total([("10.00", 1)], "12.5") == 1125
    assert invoice_total([("0.01", 1)], 50) == 2
    assert invoice_total([("0.29", 1), ("19.99", 2)], 20) == 4832
