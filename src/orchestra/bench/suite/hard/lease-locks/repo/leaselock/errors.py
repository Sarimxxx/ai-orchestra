"""Exceptions for leaselock."""


class LockError(ValueError):
    """Base error for lease lock operations."""


class LockBusyError(LockError):
    """Raised when a resource is held by another owner or waiter."""


class LockNotHeldError(LockError):
    """Raised when an operation requires a lock that is not held."""


class LeaseExpiredError(LockError):
    """Raised when an operation targets an expired lease."""


class StaleTokenError(LockError):
    """Raised when a fencing token is older than the resource's high-water mark."""
