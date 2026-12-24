"""Exceptions for jobsched."""


class SchedulerError(ValueError):
    """Base error for invalid scheduler operations."""


class UnknownDependencyError(SchedulerError):
    """Raised when a submitted job references an unknown dependency."""


class CycleError(SchedulerError):
    """Raised when a dependency would introduce a cycle."""
