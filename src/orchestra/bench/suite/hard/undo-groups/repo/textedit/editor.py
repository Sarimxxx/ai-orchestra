"""The editor: a buffer, a cursor and an undo history (README.md)."""

from __future__ import annotations

from textedit.buffer import Buffer
from textedit.history import Edit, History, Step


class Editor:
    def __init__(self, text: str = "", history_limit: int = 100) -> None:
        self.buffer = Buffer(text)
        self.history = History(history_limit)
        self.cursor = len(text)

    @property
    def text(self) -> str:
        return self.buffer.text

    def move(self, pos: int) -> None:
        self.cursor = self.buffer.check(pos)

    def _edit(self, start: int, end: int, new: str, cursor_after: int, kind: str) -> None:
        before = self.cursor
        removed = self.buffer.replace(start, end, new)
        self.cursor = cursor_after
        self.history.record(Step([Edit(start, removed, new)], before, cursor_after, kind))

    def type(self, text: str) -> None:
        if text:
            self._edit(self.cursor, self.cursor, text, self.cursor + len(text), "type")

    def backspace(self) -> None:
        if self.cursor > 0:
            self._edit(self.cursor - 1, self.cursor, "", self.cursor - 1, "backspace")

    def delete_forward(self) -> None:
        if self.cursor < len(self.buffer):
            self._edit(self.cursor, self.cursor + 1, "", self.cursor, "edit")

    def replace_all(self, old: str, new: str) -> int:
        count = 0
        for pos in reversed(self.buffer.find_all(old)):
            self._edit(pos, pos + len(old), new, len(self.buffer) - len(old) + len(new), "edit")
            count += 1
        self.cursor = len(self.buffer)
        return count

    def undo(self) -> bool:
        step = self.history.undo(self.buffer)
        if step is None:
            return False
        self.cursor = step.edits[0].pos
        return True

    def redo(self) -> bool:
        step = self.history.redo(self.buffer)
        if step is None:
            return False
        self.cursor = step.cursor_after
        return True
