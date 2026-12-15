"""Text storage with position checks."""

from __future__ import annotations


class Buffer:
    def __init__(self, text: str = "") -> None:
        self._text = text

    @property
    def text(self) -> str:
        return self._text

    def __len__(self) -> int:
        return len(self._text)

    def check(self, pos: int) -> int:
        if not 0 <= pos <= len(self._text):
            raise ValueError(f"position {pos} outside 0..{len(self._text)}")
        return pos

    def replace(self, start: int, end: int, new: str) -> str:
        """Replace ``text[start:end]`` with ``new``; return what was removed."""
        self.check(start)
        self.check(end)
        if start > end:
            raise ValueError("start after end")
        removed = self._text[start:end]
        self._text = self._text[:start] + new + self._text[end:]
        return removed

    def find_all(self, needle: str) -> list[int]:
        """Start positions of non-overlapping occurrences, left to right."""
        if not needle:
            raise ValueError("cannot search for an empty string")
        found = []
        index = self._text.find(needle)
        while index != -1:
            found.append(index)
            index = self._text.find(needle, index + len(needle))
        return found
