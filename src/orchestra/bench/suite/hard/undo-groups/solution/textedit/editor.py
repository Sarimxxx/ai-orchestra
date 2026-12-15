"""The editor: a buffer, a cursor and an undo history (README.md)."""

from __future__ import annotations

from textedit.buffer import Buffer
from textedit.history import Edit, History, Step


class Editor:
    def __init__(self, text: str = "", history_limit: int = 100) -> None:
        self.buffer = Buffer(text)
        self.history = History(history_limit)
        self.cursor = len(text)
        #: May the next edit join the last step? (README "Undo", rules 2-4)
        self._joinable = False

    @property
    def text(self) -> str:
        return self.buffer.text

    def move(self, pos: int) -> None:
        self.cursor = self.buffer.check(pos)
        self._joinable = False

    def _joins(self, kind: str) -> bool:
        last = self.history.last
        if not self._joinable or last is None or last.kind != kind:
            return False
        if kind == "char":
            return last.edits[-1].inserted not in (" ", "\n")
        return kind == "backspace"

    def _edit(self, start: int, end: int, new: str, cursor_after: int, kind: str) -> None:
        before = self.cursor
        joins = self._joins(kind)
        removed = self.buffer.replace(start, end, new)
        self.cursor = cursor_after
        edit = Edit(start, removed, new)
        last = self.history.last
        if joins and last is not None:
            last.edits.append(edit)
            last.cursor_after = cursor_after
        else:
            self.history.record(Step([edit], before, cursor_after, kind))
        self._joinable = True

    def type(self, text: str) -> None:
        if text:
            kind = "char" if len(text) == 1 else "type"
            self._edit(self.cursor, self.cursor, text, self.cursor + len(text), kind)

    def backspace(self) -> None:
        if self.cursor > 0:
            self._edit(self.cursor - 1, self.cursor, "", self.cursor - 1, "backspace")

    def delete_forward(self) -> None:
        if self.cursor < len(self.buffer):
            self._edit(self.cursor, self.cursor + 1, "", self.cursor, "edit")

    def replace_all(self, old: str, new: str) -> int:
        positions = self.buffer.find_all(old)
        if positions:
            before = self.cursor
            # Right to left, so earlier positions stay valid; reverted in reverse order.
            edits = []
            for pos in reversed(positions):
                removed = self.buffer.replace(pos, pos + len(old), new)
                edits.append(Edit(pos, removed, new))
            self.history.record(Step(edits, before, len(self.buffer), "edit"))
            self._joinable = False
        self.cursor = len(self.buffer)
        return len(positions)

    def undo(self) -> bool:
        self._joinable = False
        step = self.history.undo(self.buffer)
        if step is None:
            return False
        self.cursor = step.cursor_before
        return True

    def redo(self) -> bool:
        self._joinable = False
        step = self.history.redo(self.buffer)
        if step is None:
            return False
        self.cursor = step.cursor_after
        return True
