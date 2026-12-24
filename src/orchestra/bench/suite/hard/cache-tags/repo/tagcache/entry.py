"""Cache entry record and inspection helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CacheEntry:
    """Stored cache entry with optional absolute expiration timestamp and tags."""

    value: Any
    expires_at: float | None
    tags: frozenset[str]

    def is_expired(self, now: float) -> bool:
        """Return ``True`` when ``now`` has reached or passed ``expires_at``."""
        return self.expires_at is not None and now >= self.expires_at

    def remaining_ttl(self, now: float) -> float | None:
        """Seconds remaining before expiration, ``0.0`` if expired, or ``None`` if persistent."""
        if self.expires_at is None:
            return None
        return max(0.0, self.expires_at - now)

    def matches_tag(self, tag: str) -> bool:
        """Return ``True`` when this entry carries ``tag``."""
        return tag in self.tags

    def describe(self, now: float) -> dict[str, Any]:
        """Return a diagnostic snapshot dictionary for inspection or logging."""
        return {
            "tags": sorted(self.tags),
            "expired": self.is_expired(now),
            "remaining_ttl": self.remaining_ttl(now),
        }

    def with_value(self, value: Any) -> CacheEntry:
        """Return a copy of this entry holding ``value`` with identical TTL and tags."""
        return CacheEntry(value=value, expires_at=self.expires_at, tags=self.tags)

    def with_tags(self, tags: frozenset[str]) -> CacheEntry:
        """Return a copy of this entry with its tag set replaced."""
        return CacheEntry(value=self.value, expires_at=self.expires_at, tags=tags)

    def is_persistent(self) -> bool:
        """Return ``True`` when the entry has no expiration timestamp."""
        return self.expires_at is None
