"""Everything ai-orchestra prints is safe for a terminal.

Agents write much of what we print (answers, findings, plans, step details, notes), and
a repository can steer what they write. Escape sequences, control characters and bidi
overrides in that text could clear lines, move the cursor, retitle the window or reorder
what the person reads, e.g. hide a finding or fake a prompt. Instead of trusting every
``print`` to clean its fields, ``guarded()`` wraps stdout and stderr for the whole
command: whatever is written loses those characters. Newlines and tabs stay; ai-orchestra
itself never prints colours or cursor moves, so nothing legitimate is lost.
"""

from __future__ import annotations

import contextlib
import io
import re
import sys
from collections.abc import Generator
from typing import TextIO

from orchestra.core.progress import ESCAPES

#: C0 controls except tab and newline (so also a bare carriage return), DEL, C1, and the
#: bidi marks and overrides that could reorder a line.
_UNSAFE = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff"
    r"\U000e0000-\U000e007f\ufe00-\ufe0f\U000e0100-\U000e01ef]"  # Unicode tags, selectors
)


def block(text: str) -> str:
    """``text`` with its lines kept and every escape or control character removed."""
    return _UNSAFE.sub("", ESCAPES.sub("", text.replace("\r\n", "\n")))


class SafeStream(io.TextIOBase):
    """A text stream that passes everything through :func:`block`.

    A sequence split across two writes is still harmless: its ESC is removed on its own,
    and what remains is plain text."""

    def __init__(self, raw: TextIO) -> None:
        super().__init__()
        self.raw = raw

    def write(self, text: str) -> int:
        self.raw.write(block(text))
        return len(text)

    def flush(self) -> None:
        self.raw.flush()

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return self.raw.isatty()

    def fileno(self) -> int:
        return self.raw.fileno()

    @property
    def encoding(self) -> str:  # type: ignore[override]  # read-only here
        return self.raw.encoding


@contextlib.contextmanager
def guarded() -> Generator[None]:
    """Route stdout and stderr through :class:`SafeStream` inside the block."""
    saved = sys.stdout, sys.stderr
    if not isinstance(sys.stdout, SafeStream):
        sys.stdout = SafeStream(sys.stdout)
    if not isinstance(sys.stderr, SafeStream):
        sys.stderr = SafeStream(sys.stderr)
    try:
        yield
    finally:
        sys.stdout, sys.stderr = saved


@contextlib.contextmanager
def unguarded() -> Generator[None]:
    """The process's own stdout and stderr inside the block, for a protocol that owns
    them (``orchestra mcp``: stdout is the wire and carries only JSON it encodes)."""
    saved = sys.stdout, sys.stderr
    sys.stdout = saved[0].raw if isinstance(saved[0], SafeStream) else saved[0]
    sys.stderr = saved[1].raw if isinstance(saved[1], SafeStream) else saved[1]
    try:
        yield
    finally:
        sys.stdout, sys.stderr = saved
