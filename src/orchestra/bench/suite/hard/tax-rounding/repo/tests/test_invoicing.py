from decimal import Decimal

from invoicing import CreditLedger, Invoice, Money, TaxRate

STD = TaxRate("STD", Decimal("20"))


def test_simple_usd_invoice():
    inv = Invoice("USD", tax_mode="line")
    inv.add("book", Money.parse("10.00", "USD"), 2, STD)
    inv.add("pen", Money.parse("5.00", "USD"), 2, STD)
    assert inv.subtotal() == Money(3000, "USD")
    assert inv.tax_total() == Money(600, "USD")
    assert inv.grand_total() == Money(3600, "USD")
    assert inv.grand_total().format() == "36.00 USD"


def test_full_credit_note():
    inv = Invoice("USD", tax_mode="line")
    inv.add("book", Money(1000, "USD"), 2, STD)
    ledger = CreditLedger(inv)
    note = ledger.issue()
    assert note.total == -inv.grand_total()
    assert ledger.remaining() == {"book": 0}
