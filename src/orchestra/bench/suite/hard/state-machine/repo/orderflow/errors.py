"""Exception types for orderflow."""

from __future__ import annotations


class OrderError(Exception):
    """Base exception for state machine errors."""


class TransitionError(OrderError):
    """Raised when no transition exists, a definition is invalid, or max_chain is exceeded."""


class GuardRejected(OrderError):
    """Raised when matching transitions exist but every guard returned False."""


class ActionFailed(OrderError):
    """Raised when a guard, action, on_exit, or on_enter hook fails."""
