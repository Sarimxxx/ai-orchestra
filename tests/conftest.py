from __future__ import annotations

import os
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
    # The suite may itself run as a verify step of `orchestra run` (depth 1); tests start
    # at the top level unless they set a depth themselves.
    monkeypatch.delenv("ORCHESTRA_DEPTH", raising=False)
    # Messages are asserted in English whatever the language of the machine.
    monkeypatch.setenv("ORCHESTRA_LANG", "en")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Live tests talk to the real CLIs: they run only when selected with ``-m live``.

    CI splits the suite over machines: ``ORCHESTRA_SHARD=2/3`` keeps every third test,
    starting with the second."""
    if shard := os.environ.get("ORCHESTRA_SHARD"):
        part, parts = map(int, shard.split("/"))
        items[:] = items[part - 1 :: parts]
    if "live" in (config.getoption("markexpr") or ""):
        return
    skip = pytest.mark.skip(reason="talks to the real CLIs; run with -m live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)
