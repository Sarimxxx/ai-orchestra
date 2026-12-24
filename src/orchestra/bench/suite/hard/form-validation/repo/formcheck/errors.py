"""Validation error and result dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ValidationError:
    """Single validation failure bound to a canonical field path."""

    path: str
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        """Serialize error details to a JSON-friendly dictionary."""
        return {"path": self.path, "code": self.code, "message": self.message}

    def format(self) -> str:
        """Return a human-readable single-line diagnostic string."""
        return f"{self.path} [{self.code}]: {self.message}"


@dataclass
class ValidationResult:
    """Outcome of validating a form payload against a :class:`Schema`."""

    valid: bool
    data: dict[str, Any] = field(default_factory=dict)
    errors: list[ValidationError] = field(default_factory=list)

    def errors_by_path(self) -> dict[str, list[ValidationError]]:
        """Group errors by their canonical path while preserving error order."""
        grouped: dict[str, list[ValidationError]] = {}
        for err in self.errors:
            grouped.setdefault(err.path, []).append(err)
        return grouped

    def error_codes(self) -> list[str]:
        """Return the ordered list of error codes produced by validation."""
        return [err.code for err in self.errors]

    def summary(self) -> list[str]:
        """Return formatted diagnostic lines for all recorded errors."""
        return [err.format() for err in self.errors]
