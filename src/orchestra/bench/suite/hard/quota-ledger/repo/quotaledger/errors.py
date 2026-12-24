"""Exceptions for quotaledger."""

from __future__ import annotations


class QuotaError(Exception):
    """Base error for quota ledger operations."""


class QuotaExceeded(QuotaError):
    """Raised when a reservation exceeds the remaining limit of a window."""

    def __init__(self, window_name: str, message: str = "") -> None:
        super().__init__(message or f"quota exceeded for window {window_name!r}")
        self.window_name = window_name


class ReservationError(QuotaError):
    """Raised on invalid reservation lifecycle or idempotency operations."""
