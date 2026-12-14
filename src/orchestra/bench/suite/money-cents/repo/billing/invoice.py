from billing.money import to_cents


def invoice_total(lines: list[tuple[str, int]], tax_percent: float | str) -> int:
    subtotal = sum(to_cents(price) * quantity for price, quantity in lines)
    tax = subtotal * float(tax_percent) / 100
    return int(subtotal + tax)
