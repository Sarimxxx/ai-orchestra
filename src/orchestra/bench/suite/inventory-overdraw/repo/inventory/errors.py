class InventoryError(Exception):
    """Base class for inventory errors."""


class InsufficientStock(InventoryError, ValueError):
    def __init__(self, sku: str, requested: int, available: int) -> None:
        super().__init__(f"{sku}: requested {requested}, only {available} available")
        self.sku = sku
        self.requested = requested
        self.available = available
