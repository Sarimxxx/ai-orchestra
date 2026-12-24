"""Folders that agents work in, and link-safe removal.

``tempfile.mkdtemp`` (Python 3.12+) gives a new folder an owner-only ACL on Windows. Codex
runs its tools as a separate, restricted sandbox account, which then gets "access denied"
for every file: it changes nothing, yet reports success. A read-only canary in such a
folder would "pass" for the wrong reason. Folders an agent must see are therefore created
with a plain ``mkdir``, which inherits the parent's normal permissions.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

#: ``os.path.isjunction`` exists from Python 3.12; before that rmtree is the only guard.
_isjunction: Callable[[str], bool] = getattr(os.path, "isjunction", lambda _path: False)


def _force_remove(function: Callable[..., Any], path: str, _exc: object) -> None:
    # git marks its objects read-only on Windows; never change rights through a link.
    if not (Path(path).is_symlink() or _isjunction(path)):
        os.chmod(path, stat.S_IWRITE)  # noqa: PTH101 - str path from shutil
    function(path)


def rmtree(path: Path) -> None:
    """Remove a tree, including git's read-only files, without following links."""
    if not path.exists():
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_force_remove)
    else:  # pragma: no cover - Python 3.11
        shutil.rmtree(path, onerror=_force_remove)


def new_agent_dir(parent: Path, prefix: str) -> Path:
    """A fresh folder below ``parent`` with inherited (not owner-only) permissions. Its path is the
    long one: Windows may name the temp folder ``C:\\Users\\LONGNA~1``, and ``~`` is not allowed in
    the rules that keep Copilot in its folder."""
    path = parent / f"{prefix}{uuid.uuid4().hex[:12]}"
    path.mkdir(parents=True)
    return path.resolve()


@contextmanager
def agent_dir(prefix: str, parent: Path | None = None) -> Iterator[Path]:
    """Temporary folder an agent's sandbox can read and write; removed afterwards."""
    path = new_agent_dir(parent or Path(tempfile.gettempdir()), prefix)
    try:
        yield path
    finally:
        rmtree(path)
