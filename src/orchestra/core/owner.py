"""Which process owns a run, and stopping it safely (``orchestra cancel``).

Every run records its owner: the PID and that process's start time. A PID alone is not
enough, since Windows and POSIX reuse PIDs; the pair is unique, so a stale run never
leads to killing an unrelated process. Without a start time (an unsupported platform)
there is no forced stop, only the cooperative one.
"""

from __future__ import annotations

import functools
import os
import signal
import sys
from collections.abc import Callable
from pathlib import Path

if sys.platform == "win32":
    from orchestra.core import winjob


def _posix_started(pid: int) -> str | None:  # pragma: no cover - POSIX
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
    except OSError:
        return None
    # field 22 (starttime); the command name in (...) may itself hold spaces
    fields = text.rsplit(")", 1)[-1].split()
    if not fields or fields[0] in ("Z", "X"):  # a zombie or dead process is gone
        return None
    return fields[19] if len(fields) > 19 else None


def _posix_kill(pid: int, token: str) -> bool:  # pragma: no cover - POSIX
    if _posix_started(pid) != token:
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    return True


def started(pid: int) -> str | None:
    """A token for "the process ``pid`` as started"; ``None`` if gone or unknown."""
    if sys.platform == "win32":
        ticks = winjob.process_started(pid)
        return None if ticks is None else str(ticks)
    else:  # pragma: no cover - POSIX
        return _posix_started(pid)


def _posix_parent(pid: int) -> int | None:  # pragma: no cover - POSIX
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
    except OSError:
        return None
    fields = text.rsplit(")", 1)[-1].split()
    return int(fields[1]) if len(fields) > 1 and fields[1].isdigit() else None


def _parents() -> Callable[[int], int | None]:
    if sys.platform == "win32":
        return winjob.parent_pids().get
    else:  # pragma: no cover - POSIX
        return _posix_parent


def ancestors(limit: int = 32) -> list[tuple[int, str]]:
    """This process's parent, grandparent and so on, each as (PID, start token).

    A recorded parent PID may have been reused by a newer process: the walk stops at a
    "parent" that started after its child, or whose start is unknown. Empty where start
    times are unknown (macOS), so callers fall back to the ``ORCHESTRA_DEPTH`` guard."""
    parent_of = _parents()
    chain: list[tuple[int, str]] = []
    pid, token = me()
    seen = {pid}
    while len(chain) < limit and token is not None:
        parent = parent_of(pid)
        if parent is None or parent <= 0 or parent in seen:
            break
        parent_token = started(parent)
        if parent_token is None or _later(parent_token, token):
            break
        chain.append((parent, parent_token))
        seen.add(parent)
        pid, token = parent, parent_token
    return chain


def _later(first: str, second: str) -> bool:
    """Whether start token ``first`` is after ``second`` (tokens are tick counts)."""
    try:
        return int(first) > int(second)
    except ValueError:
        return True


#: Set once by a long-lived host (the window, the MCP server); see :func:`become_host`.
_host = False


def become_host() -> None:
    """Mark this process as a long-lived host that runs work for several callers. Its
    runs record it, and ``orchestra cancel`` then only asks such a run to stop and never
    kills the process, which would end the host's other work too (audit K8)."""
    global _host  # noqa: PLW0603 - one flag for the whole process, like its PID
    _host = True


def is_host() -> bool:
    return _host


@functools.cache
def me() -> tuple[int, str | None]:
    """This process: its PID and start token."""
    pid = os.getpid()
    return pid, started(pid)


def alive(pid: int, token: str | None) -> bool:
    """Whether the owner still runs (same PID *and* same start)."""
    return token is not None and started(pid) == token


def kill(pid: int, token: str | None) -> bool:
    """Stop the owner by force; ``False`` if it is not the same process any more.

    On Windows its agent CLIs die with it: their Job Objects kill on close."""
    if token is None or pid == os.getpid():
        return False
    if sys.platform == "win32":
        return winjob.terminate_if_started(pid, int(token))
    else:  # pragma: no cover - POSIX
        return _posix_kill(pid, token)
