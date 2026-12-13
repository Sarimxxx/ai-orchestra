"""Shared test utilities (imported by conftest and test modules)."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

HELPER = Path(__file__).parent / "helpers" / "child.py"
IS_WINDOWS = sys.platform == "win32"


def pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        from orchestra.core import winjob

        return winjob.pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_until_dead(pid: int, timeout_s: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.05)
    return not pid_alive(pid)
