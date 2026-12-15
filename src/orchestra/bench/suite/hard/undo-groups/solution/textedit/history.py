"""Undo history: steps of edits that can be reverted and re-applied."""

from __future__ import annotations

from dataclasses import dataclass, field

from textedit.buffer import Buffer


@dataclass(frozen=True)
class Edit:
    """``removed`` at ``pos`` was replaced with ``inserted``."""

    pos: int
    removed: str
    inserted: str

    def apply(self, buffer: Buffer) -> None:
        buffer.replace(self.pos, self.pos + len(self.removed), self.inserted)

    def revert(self, buffer: Buffer) -> None:
        buffer.replace(self.pos, self.pos + len(self.inserted), self.removed)


@dataclass
class Step:
    """One undo step: edits in the order they were made."""

    edits: list[Edit] = field(default_factory=list)
    cursor_before: int = 0
    cursor_after: int = 0
    #: What made the step: "char" (one-character typing), "type", "backspace" or "edit".
    kind: str = "edit"

    def apply(self, buffer: Buffer) -> None:
        for edit in self.edits:
            edit.apply(buffer)

    def revert(self, buffer: Buffer) -> None:
        for edit in reversed(self.edits):
            edit.revert(buffer)


class History:
    def __init__(self, limit: int = 100) -> None:
        if limit <= 0:
            raise ValueError("limit must be positive")
        self.limit = limit
        self._undo: list[Step] = []
        self._redo: list[Step] = []

    def record(self, step: Step) -> None:
        """A new step: clears the redo history and keeps at most ``limit`` steps."""
        self._undo.append(step)
        self._redo.clear()
        del self._undo[: -self.limit]

    @property
    def last(self) -> Step | None:
        return self._undo[-1] if self._undo else None

    def undo(self, buffer: Buffer) -> Step | None:
        if not self._undo:
            return None
        step = self._undo.pop()
        step.revert(buffer)
        self._redo.append(step)
        return step

    def redo(self, buffer: Buffer) -> Step | None:
        if not self._redo:
            return None
        step = self._redo.pop()
        step.apply(buffer)
        self._undo.append(step)
        return step

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def __len__(self) -> int:
        return len(self._undo)
