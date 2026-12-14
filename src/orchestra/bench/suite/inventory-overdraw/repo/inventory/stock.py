from collections import defaultdict


class Stock:
    def __init__(self) -> None:
        self._qty: defaultdict[str, int] = defaultdict(int)

    def add(self, sku: str, qty: int) -> None:
        if qty <= 0:
            raise ValueError("quantity must be positive")
        self._qty[sku] += qty

    def remove(self, sku: str, qty: int) -> None:
        if qty <= 0:
            raise ValueError("quantity must be positive")
        self._qty[sku] -= qty

    def remove_many(self, items: dict[str, int]) -> None:
        for sku, qty in items.items():
            self.remove(sku, qty)

    def quantity(self, sku: str) -> int:
        return self._qty.get(sku, 0)

    def total_units(self) -> int:
        return sum(self._qty.values())
