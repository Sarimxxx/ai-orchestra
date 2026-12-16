"""``orchestra logs`` / ``orchestra cancel``: the run log, the cancel flag, owner checks."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from orchestra import runctl
from orchestra.cli import main
from orchestra.core import owner
from orchestra.core.state import CANCEL_KEY, OWNER_PID, OWNER_STARTED, PARENT_KEY, StateStore
from orchestra.modes.run import RunEngine
from orchestra.providers import Antigravity, Codex
from orchestra.service import STATE_FILE_NAME
from tests.unit.test_run import make, repo, settings

__all__ = ["repo"]  # the fixture

CAN_FORCE = sys.platform == "win32" or sys.platform.startswith("linux")


def _store(tmp_path: Path) -> StateStore:
    return StateStore(tmp_path / "s.sqlite3")


def _set_owner(store: StateStore, run_id: int, pid: int | None, token: str | None) -> None:
    for key, value in ((OWNER_PID, pid), (OWNER_STARTED, token)):
        if value is None:
            store._db.execute("DELETE FROM run_meta WHERE run_id = ? AND key = ?", (run_id, key))
        else:
            store.set_meta(run_id, key, str(value))


def _dead_pid() -> int:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


# ------------------------------------------------------------------- the engine
def test_a_cancel_stops_the_running_agent_and_resume_continues(tmp_path: Path, repo: Path) -> None:
    store = _store(tmp_path)
    providers = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity, "hang")}
    engine = RunEngine(settings(tmp_path), providers, store)  # type: ignore[arg-type]
    engine.cancel_poll_s = 0.05

    async def cancel_once_planning() -> tuple[object, float]:
        running = asyncio.create_task(engine.run("auto", "make f return 2", repo))
        run_id = 0
        for _ in range(400):  # the planner (agy, "hang") sleeps for ten minutes
            await asyncio.sleep(0.05)
            runs = store.list_runs(mode_prefix="run:")
            if runs and store.events([runs[0].id]):
                run_id = runs[0].id
                break
        assert run_id, "the run never started"
        await asyncio.sleep(0.3)  # let the agent's process start
        asked = time.monotonic()
        store.request_cancel(run_id)
        return await running, time.monotonic() - asked

    report, took = asyncio.run(cancel_once_planning())
    assert report.status == "cancelled"  # type: ignore[attr-defined]
    assert took < 15, "the hanging agent was not stopped"
    run_id = report.run_id  # type: ignore[attr-defined]
    assert store.run_status(run_id) == "cancelled"
    assert store.steps(run_id)[0][1:3] == ("plan", "cancelled")
    lines = [event.line for event in store.events([run_id])]
    assert lines[0].startswith("[1/4] plan") and lines[-1] == "cancelled"

    fixed = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    resumed = asyncio.run(
        RunEngine(settings(tmp_path), fixed, store).resume(run_id)  # type: ignore[arg-type]
    )
    assert resumed.status == "done", resumed.steps
    assert CANCEL_KEY not in store.meta(run_id), "--resume clears the cancel flag"
    store.close()


def test_a_cancelled_parent_stops_its_children(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        race = store.start_run("race:auto")
        racer = store.start_run("run:auto")
        store.set_meta(racer, PARENT_KEY, str(race))
        assert store.children(race) == [racer]
        assert not store.cancel_requested(racer)
        store.request_cancel(race)
        assert store.cancel_requested(racer) and store.cancel_requested(race)
        store.clear_cancel(race)
        assert not store.cancel_requested(racer)


# ------------------------------------------------------------------- cancel
def test_cancel_of_a_finished_run_does_nothing(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        run_id = store.start_run("ask")
        store.finish_run(run_id, "done")
        found = runctl.cancel(store, run_id)
        assert (found.how, found.status) == ("finished", "done")
        assert CANCEL_KEY not in store.meta(run_id)
        with pytest.raises(KeyError):
            runctl.cancel(store, 999)


def test_cancel_waits_for_the_run_to_stop_itself(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        run_id = store.start_run("run:auto")  # owned by this (live) test process
        store.set_step(run_id, 0, "plan", "running")
        naps: list[float] = []

        def engine_reacts(seconds: float) -> None:
            naps.append(seconds)
            assert store.cancel_requested(run_id)
            store.mark_cancelled(run_id)

        found = runctl.cancel(store, run_id, wait_s=5, sleep=engine_reacts)
        assert (found.how, found.status) == ("stopped", "cancelled")
        assert naps == [runctl.POLL_S]
        assert store.steps(run_id)[0][2] == "cancelled"


def test_a_run_whose_process_is_gone_is_marked_at_once(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        run_id = store.start_run("race:auto")
        child = store.start_run("run:auto")
        store.set_meta(child, PARENT_KEY, str(run_id))
        _set_owner(store, run_id, _dead_pid(), "1")

        def never(_seconds: float) -> None:
            raise AssertionError("a dead owner needs no waiting")

        found = runctl.cancel(store, run_id, sleep=never)
        assert (found.how, found.status) == ("stale", "cancelled")
        assert store.run_status(child) == "cancelled"


def test_runs_without_a_recorded_owner(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        old = store.start_run("run:auto")
        _set_owner(store, old, None, None)  # from before owners were recorded
        found = runctl.cancel(store, old, wait_s=0)
        assert (found.how, found.status) == ("stale", "cancelled")
        unknown = store.start_run("run:auto")
        _set_owner(store, unknown, 4242, None)  # a platform without start times
        found = runctl.cancel(store, unknown, wait_s=0)
        assert (found.how, found.status) == ("timeout", "running")


@pytest.mark.skipif(not CAN_FORCE, reason="no process start times on this platform")
def test_a_stuck_owner_is_killed_with_all_its_runs(tmp_path: Path) -> None:
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        token = owner.started(sleeper.pid)
        assert token is not None and owner.alive(sleeper.pid, token)
        assert not owner.kill(sleeper.pid, token + "0"), "a reused PID must not be hit"
        assert sleeper.poll() is None
        with _store(tmp_path) as store:
            first, second = store.start_run("run:auto"), store.start_run("run:docs")
            for run_id in (first, second):
                _set_owner(store, run_id, sleeper.pid, token)
            found = runctl.cancel(store, first, wait_s=0)
            assert (found.how, found.status) == ("forced", "cancelled")
            assert sleeper.wait(timeout=10) is not None
            assert store.run_status(second) == "cancelled", "the batch died with its process"
            assert not owner.alive(sleeper.pid, token)
    finally:
        if sleeper.poll() is None:
            sleeper.kill()


def test_owner_never_kills_itself() -> None:
    pid, token = owner.me()
    assert owner.alive(pid, token)
    assert not owner.kill(pid, token)
    assert not owner.alive(pid, None)


# ------------------------------------------------------------------- logs
def test_follow_prints_new_lines_until_the_run_ends(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        run_id = store.start_run("escalate:auto")
        store.add_event(run_id, "escalate: quick → codex …")
        out: list[str] = []
        assert runctl.follow(store, run_id, out.append, keep_going=False) == "running"
        assert len(out) == 1 and out[0].endswith("escalate: quick → codex …")

        def later(_seconds: float) -> None:
            rung = store.start_run("run:auto")
            store.set_meta(rung, PARENT_KEY, str(run_id))
            store.add_event(rung, "\x1b[2J[1/4] plan …" + "x" * 1000)
            store.finish_run(run_id, "done")

        out.clear()
        assert runctl.follow(store, run_id, out.append, sleep=later) == "done"
        assert out[1].split(" ", 1)[1].startswith(f"[run {run_id + 1}] [1/4] plan")
        assert "\x1b" not in out[1] and len(out[1]) < 400


# ------------------------------------------------------------------- the CLI
def test_cli_logs_and_cancel(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with StateStore(tmp_path / "state" / STATE_FILE_NAME) as store:
        run_id = store.start_run("run:auto")
        store.set_step(run_id, 0, "plan", "done", "2 steps: \x1b[31mred\x1b[0m")
        store.add_event(run_id, "[1/4] plan …")
        store.finish_run(run_id, "failed")
    assert main(["logs", str(run_id)]) == 0
    out = capsys.readouterr().out
    assert f"run {run_id} · run:auto · failed" in out and "[1/4] plan" in out
    assert "\x1b" not in out
    assert main(["logs", str(run_id), "--follow"]) == 0
    assert capsys.readouterr().out.rstrip().endswith(f"run {run_id}: failed")
    assert main(["logs", str(run_id), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "failed" and payload["events"][0]["line"] == "[1/4] plan …"
    assert main(["logs", str(run_id), "--json", "--follow"]) != 0
    assert main(["logs", "999"]) != 0
    assert "no run with id 999" in capsys.readouterr().err
    assert main(["cancel", str(run_id)]) == 1
    assert "already failed" in capsys.readouterr().out
    assert main(["cancel", str(run_id), "--wait", "-1"]) != 0
    with StateStore(tmp_path / "state" / STATE_FILE_NAME) as store:
        stale = store.start_run("run:auto")
        store.set_meta(stale, "worktree", str(tmp_path))
        _set_owner(store, stale, _dead_pid(), "1")
    assert main(["cancel", str(stale), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["how"] == "stale"
    with StateStore(tmp_path / "state" / STATE_FILE_NAME) as store:
        again = store.start_run("run:auto")
        store.set_meta(again, "worktree", str(tmp_path))
        _set_owner(store, again, _dead_pid(), "1")
    assert main(["cancel", str(again)]) == 0
    out = capsys.readouterr().out
    assert "marked cancelled" in out and f"--resume {again}" in out
