"""Job model with retry metadata (README.md, "Job")."""

from __future__ import annotations

from collections.abc import Iterable


class Job:
    def __init__(
        self,
        name: str,
        priority: int = 0,
        max_attempts: int = 3,
        tags: Iterable[str] | None = None,
        errors: Iterable[str] | None = None,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self.name = name
        self.priority = priority
        self.max_attempts = max_attempts
        self.tags = list(tags) if tags is not None else []
        self.errors = list(errors) if errors is not None else []
        self.attempts = 0

    def __repr__(self) -> str:
        return (
            f"Job(name={self.name!r}, priority={self.priority}, "
            f"attempts={self.attempts}/{self.max_attempts})"
        )
