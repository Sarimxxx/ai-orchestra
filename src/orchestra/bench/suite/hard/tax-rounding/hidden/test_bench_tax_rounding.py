from decimal import Decimal

import pytest

from invoicing import (
    CreditLedger,
    CreditNoteError,
    Invoice,
    Money,
    TaxRate,
    compute_tax_minor,
    round_decimal,
)

VAT25 = TaxRate("V25", Decimal("2.5"))
VAT10 = TaxRate("V10", Decimal("10"))
ZERO = TaxRate("ZERO", Decimal("0"))
STD = TaxRate("STD", Decimal("20"))


# README.md: "Rounding from Decimal to a currency's minor units uses round half to even (ROUND_HALF_EVEN, banker's rounding): e.g. 2.5 JPY -> 2, 3.5 JPY -> 4; 0.025 USD -> 2 cents, 0.035 USD -> 4 cents; 0.0025 KWD -> 2 fils, 0.0035 KWD -> 4 fils."
def test_round_decimal_half_even_all_currency_scales():
    assert round_decimal(Decimal("2.5"), "JPY") == 2
    assert round_decimal(Decimal("3.5"), "JPY") == 4
    assert round_decimal(Decimal("0.025"), "USD") == 2
    assert round_decimal(Decimal("0.035"), "USD") == 4
    assert round_decimal(Decimal("0.0025"), "KWD") == 2
    assert round_decimal(Decimal("0.0035"), "KWD") == 4
    assert round_decimal(Decimal("-2.5"), "JPY") == -2
    assert round_decimal(Decimal("-3.5"), "JPY") == -4


# README.md: "compute_tax_minor" / "Rounding from Decimal to a currency's minor units uses round half to even (ROUND_HALF_EVEN, banker's rounding)"
def test_tax_rounding_uses_half_even():
    assert compute_tax_minor(100, VAT25) == 2
    assert compute_tax_minor(140, VAT25) == 4
    assert compute_tax_minor(105, VAT10) == 10
    assert compute_tax_minor(115, VAT10) == 12


# README.md: "discount_total = round_decimal_minor(subtotal * discount_percent / 100). It is allocated across lines proportionally to each line's net amount ... using the largest remainder method in minor units"
def test_discount_allocated_with_largest_remainder_and_tie_order():
    inv = Invoice("USD", tax_mode="line", discount_percent=Decimal("10"))
    inv.add("a", Money(33, "USD"), 1, ZERO)
    inv.add("b", Money(33, "USD"), 1, ZERO)
    inv.add("c", Money(34, "USD"), 1, ZERO)
    # subtotal = 100, discount = 10. Exact shares: 3.3, 3.3, 3.4 -> floors 3, 3, 3 -> leftover 1 goes to c
    assert inv.discount_total() == Money(10, "USD")
    assert inv.line_discounts() == {
        "a": Money(3, "USD"),
        "b": Money(3, "USD"),
        "c": Money(4, "USD"),
    }

    tie = Invoice("USD", tax_mode="line", discount_percent=Decimal("1"))
    tie.add("first", Money(100, "USD"), 1, ZERO)
    tie.add("second", Money(100, "USD"), 1, ZERO)
    tie.add("third", Money(100, "USD"), 1, ZERO)
    # subtotal = 300, discount = 3; equal weights -> 1 each
    assert sum(m.minor for m in tie.line_discounts().values()) == 3

    tie2 = Invoice("JPY", tax_mode="line", discount_percent=Decimal("2"))
    tie2.add("x", Money(33, "JPY"), 1, ZERO)
    tie2.add("y", Money(33, "JPY"), 1, ZERO)
    tie2.add("z", Money(34, "JPY"), 1, ZERO)
    # discount = 2; shares: 0.66, 0.66, 0.68 -> remainders 66, 66, 68 -> z and x (earlier than y)
    assert tie2.discount_total() == Money(2, "JPY")
    assert tie2.line_discounts() == {
        "x": Money(1, "JPY"),
        "y": Money(0, "JPY"),
        "z": Money(1, "JPY"),
    }


# README.md: "discount_total = round_decimal_minor(subtotal * discount_percent / 100)."
def test_discount_total_uses_half_even():
    inv = Invoice("JPY", tax_mode="line", discount_percent=Decimal("5"))
    inv.add("a", Money(50, "JPY"), 1, ZERO)  # 50 * 5% = 2.5 -> 2 (half even)
    assert inv.discount_total() == Money(2, "JPY")


# README.md: '"line": compute tax on each line\'s taxable amount, rounded ... "summary": sum the taxable amounts of all lines sharing the same rate.code first, then compute and round tax once per rate.code'
def test_line_vs_summary_tax_modes_and_order():
    line_inv = Invoice("USD", tax_mode="line")
    line_inv.add("a", Money(105, "USD"), 1, VAT10)  # 10.5 -> 10
    line_inv.add("b", Money(105, "USD"), 1, VAT10)  # 10.5 -> 10
    line_inv.add("c", Money(100, "USD"), 1, ZERO)
    assert list(line_inv.tax_breakdown()) == ["V10", "ZERO"]
    assert line_inv.tax_breakdown() == {"V10": Money(20, "USD"), "ZERO": Money(0, "USD")}

    sum_inv = Invoice("USD", tax_mode="summary")
    sum_inv.add("a", Money(104, "USD"), 1, VAT10)  # line: 10.4 -> 10
    sum_inv.add("b", Money(104, "USD"), 1, VAT10)  # line: 10.4 -> 10
    sum_inv.add("c", Money(100, "USD"), 1, ZERO)
    # summary: taxable = 208, 10% = 20.8 -> 21
    assert list(sum_inv.tax_breakdown()) == ["V10", "ZERO"]
    assert sum_inv.tax_breakdown() == {"V10": Money(21, "USD"), "ZERO": Money(0, "USD")}
    assert sum_inv.grand_total() == Money(308 + 21, "USD")


# README.md: "invoice.convert(target_currency, fx_rate) converts each line's unit price (Decimal(unit_price.minor) / (10 ** src_decimals) * fx_rate) to target_currency minor units with ROUND_HALF_EVEN"
def test_fx_conversion_respects_jpy_and_kwd_precision():
    usd = Invoice("USD", tax_mode="summary", discount_percent=Decimal("10"))
    usd.add("item1", Money.parse("1.00", "USD"), 2, STD)
    usd.add("item2", Money.parse("1.00", "USD"), 1, ZERO)

    jpy = usd.convert("JPY", Decimal("150.5"))
    assert jpy.currency == "JPY"
    assert jpy.tax_mode == "summary"
    assert jpy.discount_percent == Decimal("10")
    assert jpy.lines[0].unit_price == Money(150, "JPY")  # 150.5 -> 150 (half even)

    kwd = usd.convert("KWD", Decimal("0.3075"))
    assert kwd.currency == "KWD"
    assert kwd.lines[0].unit_price == Money(308, "KWD")  # 307.5 -> 308 (half even)
    assert kwd.lines[0].unit_price.format() == "0.308 KWD"

    with pytest.raises(ValueError):
        usd.convert("JPY", Decimal("0"))


# README.md: "Money.parse(text, currency) rejects more than the currency's decimals fractional digits with ValueError"
def test_money_parse_and_format_multi_currency():
    assert Money.parse("500", "JPY").format() == "500 JPY"
    assert Money.parse("1.250", "KWD").format() == "1.250 KWD"
    assert Money(-5, "KWD").format() == "-0.005 KWD"
    with pytest.raises(ValueError):
        Money.parse("10.5", "JPY")
    with pytest.raises(ValueError):
        Money.parse("1.2345", "KWD")


# README.md: "issue(quantities={sku: qty, ...}) validates all entries before mutating state (atomic on error)"
def test_credit_issue_is_atomic_on_invalid_batch():
    inv = Invoice("USD", tax_mode="line")
    inv.add("a", Money(100, "USD"), 3, STD)
    inv.add("b", Money(200, "USD"), 2, STD)
    ledger = CreditLedger(inv)
    with pytest.raises(CreditNoteError):
        ledger.issue({"a": 1, "b": 5})
    assert ledger.remaining() == {"a": 3, "b": 2}
    with pytest.raises(CreditNoteError):
        ledger.issue({"a": 1, "unknown": 1})
    assert ledger.remaining() == {"a": 3, "b": 2}
    with pytest.raises(CreditNoteError):
        ledger.issue({})
    assert ledger.remaining() == {"a": 3, "b": 2}


# README.md: "For the closing credit note ... across all issued credit notes covering the full invoice: sum(note.subtotal) == -invoice.subtotal(), sum(note.discount_total) == -invoice.discount_total(), sum(note.tax_total) == -invoice.tax_total(), and sum(note.total) == -invoice.grand_total()."
def test_sequential_partial_credits_reconcile_exact_totals_with_discount_and_summary_tax():
    inv = Invoice("USD", tax_mode="summary", discount_percent=Decimal("10"))
    inv.add("a", Money(101, "USD"), 3, TaxRate("R7", Decimal("7")))
    inv.add("b", Money(103, "USD"), 3, TaxRate("R7", Decimal("7")))
    inv.add("c", Money(200, "USD"), 1, ZERO)

    ledger = CreditLedger(inv)
    n1 = ledger.issue({"a": 1, "b": 1})
    n2 = ledger.issue({"a": 1})
    n3 = ledger.issue({"a": 1, "b": 2, "c": 1})  # closing note
    notes = [n1, n2, n3]

    assert ledger.remaining() == {"a": 0, "b": 0, "c": 0}
    assert all(n.total.minor <= 0 and n.subtotal.minor <= 0 for n in notes)
    assert sum(n.subtotal.minor for n in notes) == -inv.subtotal().minor
    assert sum(n.discount_total.minor for n in notes) == -inv.discount_total().minor
    assert sum(n.tax_total.minor for n in notes) == -inv.tax_total().minor
    assert sum(n.total.minor for n in notes) == -inv.grand_total().minor
    for code, expected_tax in inv.tax_breakdown().items():
        assert sum(n.tax_breakdown.get(code, Money.zero("USD")).minor for n in notes) == -expected_tax.minor
    assert list(n3.tax_breakdown) == list(inv.tax_breakdown())


# README.md: "Each rate's tax in tax_breakdown is computed over the credited lines using the invoice's tax_mode ('line' or 'summary')"
def test_non_closing_credit_note_respects_summary_tax_mode():
    inv = Invoice("USD", tax_mode="summary")
    inv.add("a", Money(104, "USD"), 2, VAT10)
    inv.add("b", Money(104, "USD"), 2, VAT10)
    ledger = CreditLedger(inv)
    note = ledger.issue({"a": 1, "b": 1})
    # summary: 208 * 10% = 20.8 -> -21 (line mode would give -(10+10) = -20)
    assert note.tax_breakdown == {"V10": Money(-21, "USD")}
    assert note.tax_total == Money(-21, "USD")
    assert note.total == Money(-229, "USD")
