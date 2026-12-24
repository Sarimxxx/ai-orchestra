"""Tag-invalidated LRU cache with manual clock and transactions."""

from __future__ import annotations

import math
from collections import OrderedDict
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

from tagcache.clock import ManualClock
from tagcache.entry import CacheEntry
from tagcache.tags import TagIndex
from tagcache.transaction import CacheState


class TagCache:
    def __init__(self, clock: ManualClock, max_size: int | None = None) -> None:
        if max_size is not None and (isinstance(max_size, bool) or max_size < 1):
            raise ValueError("max_size must be >= 1")
        self.clock = clock
        self.max_size = max_size
        self._state = CacheState(entries=OrderedDict(), index=TagIndex())
        self._hits = 0
        self._misses = 0
        self._saved: CacheState | None = None

    def _validate_ttl(self, ttl: float | None) -> float | None:
        if ttl is None:
            return None
        if isinstance(ttl, bool) or not math.isfinite(ttl) or ttl <= 0:
            raise ValueError("ttl must be a finite positive number")
        return self.clock.now() + float(ttl)

    def set(
        self,
        key: str,
        value: Any,
        *,
        ttl: float | None = None,
        tags: Iterable[str] = (),
    ) -> None:
        expires_at = self._validate_ttl(ttl)
        tag_set = frozenset(tags)
        entries = self._state.entries
        entries[key] = CacheEntry(value=value, expires_at=expires_at, tags=tag_set)
        entries.move_to_end(key)
        self._state.index.link(key, tag_set)
        if self.max_size is not None:
            while len(entries) > self.max_size:
                old_key, old_entry = entries.popitem(last=False)
                self._state.index.unlink(old_key, old_entry.tags)

    def get(self, key: str, default: Any = None) -> Any:
        entry = self._state.entries.get(key)
        if entry is None:
            self._misses += 1
            return default
        if entry.is_expired(self.clock.now()):
            self._state.entries.pop(key, None)
            self._state.index.unlink(key, entry.tags)
            self._misses += 1
            return default
        self._state.entries.move_to_end(key)
        self._hits += 1
        return entry.value

    def delete(self, key: str) -> bool:
        entry = self._state.entries.pop(key, None)
        if entry is None:
            return False
        self._state.index.unlink(key, entry.tags)
        return not entry.is_expired(self.clock.now())

    def invalidate_tag(self, tag: str) -> int:
        keys = self._state.index.keys_for(tag)
        removed = 0
        for key in keys:
            entry = self._state.entries.pop(key, None)
            if entry is not None:
                self._state.index.unlink(key, entry.tags)
                removed += 1
        return removed

    def keys(self) -> list[str]:
        now = self.clock.now()
        return [k for k, v in self._state.entries.items() if not v.is_expired(now)]

    def tags_of(self, key: str) -> frozenset[str]:
        entry = self._state.entries.get(key)
        if entry is None or entry.is_expired(self.clock.now()):
            return frozenset()
        return entry.tags

    def stats(self) -> dict[str, int]:
        return {"hits": self._hits, "misses": self._misses}

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self._saved = self._state.clone()
        try:
            yield
        except BaseException:
            if self._saved is not None:
                self._state = self._saved
            raise
        finally:
            self._saved = None
