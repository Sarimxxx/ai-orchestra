"""Exceptions for stocklot."""


class StockError(ValueError):
    """Base error for warehouse inventory operations."""


class InsufficientStockError(StockError):
    """Raised when sellable unreserved stock cannot satisfy a request."""


class ExpiredStockError(StockError):
    """Raised when committing a reservation backed by expired stock."""


class ReservationError(StockError):
    """Raised on invalid, missing, expired, or finalized reservations."""


class ReturnError(StockError):
    """Raised on invalid or excessive shipment returns."""
