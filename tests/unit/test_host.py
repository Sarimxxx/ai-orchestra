"""A long-lived host (window, MCP server) is never killed by ``orchestra cancel`` (A.4 step 8)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from orchestra import runctl
from orchestra.application import host, monitoring
from orchestra.core import owner
from orchestra.core.state import CANCEL_KEY, OWNER_HOST, StateStore
from tests.unit.test_runctl import CAN_FORCE, _dead_pid, _set_owner


@pytest.fixture
def as_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(owner, "_host", False)  # restored after the test
    host.become_host()


def test_runs_of_a_host_are_marked(tmp_path: Path, as_host: None) -> None:
    assert owner.is_host()
    with StateStore(tmp_path / "s.sqlite3") as store:
        run_id = store.start_run("run:fix")
        assert store.meta(run_id)[OWNER_HOST] == "1"


def test_a_cli_claim_drops_the_host_mark(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(owner, "_host", True)
    with StateStore(tmp_path / "s.sqlite3") as store:
        run_id = store.start_run("run:fix")
        store.finish_run(run_id, "cancelled")
        monkeypatch.setattr(owner, "_host", False)  # resumed from a terminal
        assert store.claim(run_id) is None
        assert OWNER_HOST not in store.meta(run_id)
        store.finish_run(run_id, "cancelled")
        monkeypatch.setattr(owner, "_host", True)  # and back in the window
        assert store.claim(run_id) is None
        assert store.meta(run_id)[OWNER_HOST] == "1"


def test_cli_runs_are_not_marked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(owner, "_host", False)
    with StateStore(tmp_path / "s.sqlite3") as store:
        assert OWNER_HOST not in store.meta(store.start_run("run:fix"))


@pytest.mark.skipif(not CAN_FORCE, reason="no process start times on this platform")
def test_cancel_only_asks_a_live_host_even_with_force(tmp_path: Path) -> None:
    window = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        token = owner.started(window.pid)
        assert token is not None
        with StateStore(tmp_path / "s.sqlite3") as store:
            run_id, other = store.start_run("run:fix"), store.start_run("run:docs")
            for each in (run_id, other):
                _set_owner(store, each, window.pid, token)
                store.set_meta(each, OWNER_HOST, "1")
            found = runctl.cancel(store, run_id, wait_s=0, force=True)
            assert (found.how, found.status) == ("timeout", "running")
            assert "window or MCP server" in found.detail
            assert window.poll() is None, "the host was killed"
            assert CANCEL_KEY in store.meta(run_id), "the run was still asked to stop"
            assert CANCEL_KEY not in store.meta(other)
            assert monitoring.snapshot(store, run_id).cancel_requested
    finally:
        window.kill()
        window.wait(timeout=10)


def test_a_gone_host_is_marked_like_any_gone_owner(tmp_path: Path) -> None:
    with StateStore(tmp_path / "s.sqlite3") as store:
        run_id = store.start_run("run:fix")
        _set_owner(store, run_id, _dead_pid(), "1")
        store.set_meta(run_id, OWNER_HOST, "1")
        found = runctl.cancel(store, run_id, wait_s=0)
        assert (found.how, found.status) == ("stale", "cancelled")
