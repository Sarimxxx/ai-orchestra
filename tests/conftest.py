from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from orchestra.core.env import build_child_env
from tests.support import HELPER


@pytest.fixture
def child_argv() -> Callable[..., tuple[str, ...]]:
    """argv that runs ``tests/helpers/child.py`` with the current interpreter."""

    def make(*args: str) -> tuple[str, ...]:
        return (sys.executable, str(HELPER), *args)

    return make


@pytest.fixture
def child_env() -> dict[str, str]:
    return build_child_env()


@pytest.fixture(autouse=True)
def _isolated_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never touch the real user config/state from tests."""
    monkeypatch.setenv("ORCHESTRA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ORCHESTRA_STATE_DIR", str(tmp_path / "state"))
