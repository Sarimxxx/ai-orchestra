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
    if sys.platform != "win32":  # pragma: no cover - POSIX
        return _posix_started(pid)
    ticks = winjob.process_started(pid)
    return None if ticks is None else str(ticks)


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
    if sys.platform != "win32":  # pragma: no cover - POSIX
        return _posix_kill(pid, token)
    return winjob.terminate_if_started(pid, int(token))
