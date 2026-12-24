"""Transaction frame helpers and diagnostics."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass

from tagcache.entry import CacheEntry
from tagcache.tags import TagIndex


@dataclass
class CacheState:
    """Mutable cache storage paired with its reverse tag index."""

    entries: OrderedDict[str, CacheEntry]
    index: TagIndex

    def clone(self) -> CacheState:
        cloned_index = TagIndex()
        cloned_index.merge_shallow(self.index)
        return CacheState(entries=OrderedDict(self.entries), index=cloned_index)

    def live_count(self, now: float) -> int:
        """Count entries that have not yet expired at timestamp ``now``."""
        return sum(1 for entry in self.entries.values() if not entry.is_expired(now))

    def expired_keys(self, now: float) -> list[str]:
        """Return keys whose expiration timestamp has been reached at ``now``."""
        return [key for key, entry in self.entries.items() if entry.is_expired(now)]

    def keys_with_tag(self, tag: str, now: float) -> list[str]:
        """Return live keys carrying ``tag`` in LRU order (oldest first)."""
        candidates = self.index.keys_for(tag)
        return [
            key
            for key, entry in self.entries.items()
            if key in candidates and not entry.is_expired(now)
        ]

    def summary(self, now: float) -> dict[str, int]:
        """Return counts of total, live, and expired entries."""
        total = len(self.entries)
        live = self.live_count(now)
        return {"total": total, "live": live, "expired": total - live}
