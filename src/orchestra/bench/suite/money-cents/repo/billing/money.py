def to_cents(amount: str) -> int:
    return int(float(amount) * 100)


def split(total_cents: int, parts: int) -> list[int]:
    base = total_cents // parts
    return [base] * parts
