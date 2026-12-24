"""Half-open integer interval type (README.md, "Interval")."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class Interval:
    """Represents the half-open integer range ``[start, end)``."""

    start: int
    end: int

    def __post_init__(self) -> None:
        if self.start >= self.end:
            raise ValueError(f"invalid interval [{self.start}, {self.end}): start must be < end")

    @property
    def duration(self) -> int:
        """Length of the interval."""
        return self.end - self.start

    def overlaps(self, other: Interval) -> bool:
        """True if the two half-open intervals share at least one unit."""
        return self.start < other.end and other.start < self.end

    def touches(self, other: Interval) -> bool:
        """True if the two intervals overlap or meet at an endpoint."""
        return self.start <= other.end and other.start <= self.end
