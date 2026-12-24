"""Exceptions for treesync."""


class SyncError(ValueError):
    """Base error for tree synchronization."""


class SyncConflictError(SyncError):
    """Raised when applying a plan with unresolved conflicts."""
