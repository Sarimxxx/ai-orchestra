"""Exceptions for hookbox."""


class WebhookError(ValueError):
    """Base error for webhook receiver operations."""


class PayloadConflictError(WebhookError):
    """Raised when an event ID is reused with a different stream, seq, or payload."""


class SequenceConflictError(WebhookError):
    """Raised when two different event IDs occupy the same buffered sequence slot."""


class ReentrancyError(WebhookError):
    """Raised when a handler re-enters receive() for the same stream."""
