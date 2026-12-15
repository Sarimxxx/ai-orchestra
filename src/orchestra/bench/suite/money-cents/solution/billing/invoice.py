from decimal import ROUND_HALF_UP, Decimal

from billing.money import to_cents


def invoice_total(lines: list[tuple[str, int]], tax_percent: float | str) -> int:
    subtotal = sum(to_cents(price) * quantity for price, quantity in lines)
    tax = (Decimal(subtotal) * Decimal(str(tax_percent)) / 100).quantize(
        Decimal(1), rounding=ROUND_HALF_UP
    )
    return subtotal + int(tax)
