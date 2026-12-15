"""The editing core of a small text editor. See README.md."""

from textedit.buffer import Buffer
from textedit.editor import Editor
from textedit.history import History, Step

__all__ = ["Buffer", "Editor", "History", "Step"]
