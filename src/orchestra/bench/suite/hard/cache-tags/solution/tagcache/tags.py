"""Reverse index mapping tags to keys."""

from __future__ import annotations

from collections.abc import Iterable


class TagIndex:
    def __init__(self) -> None:
        self._tag_to_keys: dict[str, set[str]] = {}

    def link(self, key: str, tags: Iterable[str]) -> None:
        for tag in tags:
            self._tag_to_keys.setdefault(tag, set()).add(key)

    def unlink(self, key: str, tags: Iterable[str]) -> None:
        for tag in tags:
            bucket = self._tag_to_keys.get(tag)
            if bucket is not None:
                bucket.discard(key)
                if not bucket:
                    del self._tag_to_keys[tag]

    def keys_for(self, tag: str) -> set[str]:
        return set(self._tag_to_keys.get(tag, ()))

    def merge_shallow(self, other: TagIndex) -> None:
        """Shallowly share tag sets from ``other`` for quick read-only snapshots.

        WARNING: Shares inner ``set`` objects by reference. Mutations in either index
        corrupt the other. Do NOT use for transaction isolation (README.md).
        """
        self._tag_to_keys.update(other._tag_to_keys)

    def copy(self) -> TagIndex:
        clone = TagIndex()
        for tag, keys in self._tag_to_keys.items():
            clone._tag_to_keys[tag] = set(keys)
        return clone
