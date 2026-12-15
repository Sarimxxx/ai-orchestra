"""GitHub-style anchor slugs."""

from __future__ import annotations

import re

_DROP = re.compile(r"[^\w\- ]", re.UNICODE)


def slugify(text: str) -> str:
    """Lowercase, drop punctuation except '-' and '_', spaces become '-'."""
    return _DROP.sub("", text.strip().lower()).replace(" ", "-")


class SlugRegistry:
    """Numbers repeated slugs: ``usage``, ``usage-1``, ``usage-2`` …"""

    def __init__(self) -> None:
        self._seen: dict[str, int] = {}

    def add(self, text: str) -> str:
        base = slugify(text)
        count = self._seen.get(base, 0)
        self._seen[base] = count + 1
        return base if count == 0 else f"{base}-{count}"
