"""Exceptions for roombook."""


class BookingError(ValueError):
    """Raised when booking input or target state is invalid."""


class ConflictError(BookingError):
    """Raised when a booking interval overlaps an existing booking."""
