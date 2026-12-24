"""Exception types for hookbus."""

from __future__ import annotations


class HookError(Exception):
    """Base error for plugin hook registration and execution."""


class CycleError(HookError):
    """Raised when before/after constraints form a cycle."""
