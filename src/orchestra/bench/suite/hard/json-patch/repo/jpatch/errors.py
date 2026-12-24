"""Exceptions for jpatch."""


class PatchError(ValueError):
    """Base error for JSON Patch operations."""


class PatchPointerError(PatchError):
    """Raised on invalid or unresolvable JSON Pointer."""


class PatchTestError(PatchError):
    """Raised when a test operation fails."""


class PatchConflictError(PatchError):
    """Raised on conflicting operations such as moving into a descendant."""
