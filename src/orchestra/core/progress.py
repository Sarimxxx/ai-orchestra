"""Live progress: one short line per agent step, printed while the CLIs work.

Providers turn their JSONL events into short texts (``Read app.py``, ``run pytest``) and
hand them to the reporter set for the current command with :func:`reporting`. Nothing is
reported unless a command sets one, so library use, tests and benchmarks stay quiet.

Event text comes from another program's output, so :func:`clean` strips terminal escape
sequences and control characters before anything reaches the terminal.
"""

from __future__ import annotations

import contextlib
import re
import sys
import time
from collections.abc import Callable, Generator, Mapping
from contextvars import ContextVar
from pathlib import Path, PurePath
from typing import TextIO

#: ``report(who, text)``: ``who`` is the provider name, ``text`` one short step.
ProgressFn = Callable[[str, str], None]

_current: ContextVar[ProgressFn | None] = ContextVar("orchestra_progress", default=None)

#: CSI, OSC and two-byte escape sequences (also used by ``core.terminal``).
ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
#: C0/C1 controls, DEL, and bidi overrides that could reorder what the user reads.
_UNSAFE = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff"
    r"\U000e0000-\U000e007f\ufe00-\ufe0f\U000e0100-\U000e01ef]"  # Unicode tags, selectors
)
_SPACES = re.compile(r"\s+")
DEFAULT_WIDTH = 100

#: Tool argument keys worth showing, most telling first (matched case-insensitively).
_ARG_KEYS = (
    "command",
    "commandline",
    "cmd",
    "file_path",
    "filepath",
    "path",
    "absolutepath",
    "pattern",
    "query",
    "url",
    "description",
)
_SHELL_WRAPPER = re.compile(
    r"""^\s*"?(?:[^"]*[\\/])?(?:powershell|pwsh|bash|zsh|sh|cmd)(?:\.exe)?"?\s+"""
    r"""(?:-NoProfile\s+|-NonInteractive\s+|-NoLogo\s+|-l\s+)*(?:-Command|-lc|-c|/c)\s+(.*)$""",
    re.IGNORECASE | re.DOTALL,
)


def current() -> ProgressFn | None:
    return _current.get()


@contextlib.contextmanager
def reporting(report: ProgressFn | None) -> Generator[None]:
    """Send progress from everything run inside the block (asyncio tasks included)."""
    token = _current.set(report)
    try:
        yield
    finally:
        _current.reset(token)


def clean(text: str, width: int = DEFAULT_WIDTH) -> str:
    """One safe line: no escapes or control characters, at most ``width`` characters."""
    text = _UNSAFE.sub(" ", ESCAPES.sub("", text))
    text = _SPACES.sub(" ", text).strip()
    return text if len(text) <= width else text[: width - 1].rstrip() + "…"


def short_path(value: str, cwd: Path | None) -> str:
    """``value`` relative to ``cwd`` when it lies inside it, else unchanged."""
    if cwd is None:
        return value
    with contextlib.suppress(ValueError, OSError):
        path = PurePath(value)
        if path.is_absolute():
            relative = path.relative_to(cwd)
            return str(relative) if str(relative) != "." else "."
    return value


def unwrap_shell(command: str) -> str:
    """``powershell.exe -Command 'ls'`` → ``ls``: show what the agent actually runs."""
    match = _SHELL_WRAPPER.match(command)
    if not match:
        return command
    inner = match.group(1).strip()
    if len(inner) >= 2 and inner[0] == inner[-1] and inner[0] in "'\"":
        inner = inner[1:-1]
    return inner


def describe_tool(name: object, arguments: object, cwd: Path | None = None) -> str | None:
    """``Read`` + ``{"file_path": ".../app.py"}`` → ``Read app.py``."""
    if not isinstance(name, str) or not name.strip():
        return None
    detail = ""
    if isinstance(arguments, Mapping):
        lowered = {str(key).lower(): value for key, value in arguments.items()}
        for key in _ARG_KEYS:
            value = lowered.get(key)
            if isinstance(value, str) and value.strip():
                if key in ("command", "commandline", "cmd"):
                    detail = unwrap_shell(value)
                else:
                    detail = short_path(value, cwd)
                break
    return f"{name.strip()} {detail}".strip()


class StderrReporter:
    """Prints ``  12s codex      run pytest -q`` lines; repeats of the last line are dropped."""

    def __init__(self, stream: TextIO | None = None, *, width: int = DEFAULT_WIDTH) -> None:
        self._stream = stream
        self._width = width
        self._started = time.monotonic()
        self._last: dict[str, str] = {}

    def __call__(self, who: str, text: str) -> None:
        line = clean(text, self._width)
        if not line or self._last.get(who) == line:
            return
        self._last[who] = line
        elapsed = time.monotonic() - self._started
        stream = self._stream if self._stream is not None else sys.stderr
        stream.write(f"  {elapsed:4.0f}s {who:<12} {line}\n")
        stream.flush()
