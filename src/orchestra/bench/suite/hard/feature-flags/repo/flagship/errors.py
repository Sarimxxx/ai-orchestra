"""Exceptions for flagship."""

from __future__ import annotations


class FlagError(ValueError):
    """Base exception for feature flag errors."""


class CycleError(FlagError):
    """Raised when environment inheritance or flag prerequisites form a cycle."""
