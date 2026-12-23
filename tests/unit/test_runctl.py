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
from orchestra.core import owner, state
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
            assert (found.how, found.status) == ("timeout", "running"), "R9: a batch is spared"
            assert f"also runs {second}" in found.detail and sleeper.poll() is None
            found = runctl.cancel(store, first, wait_s=0, force=True)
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


# ------------------------------------------------------------------- Ctrl+C
def test_ctrl_c_marks_this_process_runs_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from orchestra import cli

    path = tmp_path / "state" / STATE_FILE_NAME
    with StateStore(path) as store:
        foreign = store.start_run("run:auto")
        _set_owner(store, foreign, 4242, "1")  # another process: left alone
        state._RUNS_HERE.discard((str(path.resolve()), foreign))
        mine = store.start_run("run:auto")
        store.set_step(mine, 0, "implement", "running")

    def interrupted(_args: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_cmd_history", interrupted)
    assert main(["history"]) == 130
    assert f"runs marked cancelled: {mine}" in capsys.readouterr().err
    with StateStore(path) as store:
        assert store.run_status(mine) == "cancelled"
        assert store.steps(mine)[0][2] == "cancelled"
        assert store.run_status(foreign) == "running"


def test_a_cancel_stops_the_shared_plan_of_a_race(tmp_path: Path, repo: Path) -> None:
    from orchestra import race
    from orchestra.providers import ClaudeCode
    from orchestra.roles import parse_roles

    store = _store(tmp_path)
    providers = {
        "codex": make(Codex),
        "claude-code": make(ClaudeCode),
        "antigravity": make(Antigravity, "hang"),  # the planner never answers
    }
    engine = RunEngine(settings(tmp_path), providers, store)  # type: ignore[arg-type]
    engine.cancel_poll_s = 0.05

    async def cancel_while_planning() -> race.RaceReport:
        racing = asyncio.create_task(
            race.run_race(engine, "auto", "make f return 2", repo, parse_roles("codex,claude"))
        )
        for _ in range(400):
            await asyncio.sleep(0.05)
            if runs := store.list_runs(mode_prefix="race:"):
                break
        await asyncio.sleep(0.5)
        store.request_cancel(runs[0].id)
        return await racing

    started = time.monotonic()
    found = asyncio.run(cancel_while_planning())
    assert time.monotonic() - started < 30
    assert found.status == "cancelled" and not found.entries
    assert found.notes[0] == "no shared plan: cancelled by 'orchestra cancel'"
    assert store.run_status(found.race_id or 0) == "cancelled"
    store.close()


# ------------------------------------------------------------------- audit fixes
def test_resume_claims_the_run(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        run_id = store.start_run("run:auto")
        _set_owner(store, run_id, _dead_pid(), "1")
        store.request_cancel(run_id)
        store.mark_cancelled(run_id)
        assert store.claim(run_id) is None
        pid, token = owner.me()
        meta = store.meta(run_id)
        assert store.run_status(run_id) == "running", "a resumed run is running again"
        assert meta[OWNER_PID] == str(pid) and meta.get(OWNER_STARTED) == token
        assert CANCEL_KEY not in meta
        assert store.get_run(run_id).finished_at is None


@pytest.mark.skipif(not CAN_FORCE, reason="no process start times on this platform")
def test_a_run_still_owned_by_a_live_process_cannot_be_resumed(tmp_path: Path) -> None:
    from orchestra.core.errors import OrchestraError

    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        token = owner.started(sleeper.pid)
        with _store(tmp_path) as store:
            run_id = store.start_run("run:auto")
            store.set_meta(run_id, "mode", "auto")
            store.set_meta(run_id, "task", "t")
            store.set_meta(run_id, "cwd", str(tmp_path))
            _set_owner(store, run_id, sleeper.pid, token)
            assert store.claim(run_id) == (sleeper.pid, token)
            assert store.meta(run_id)[OWNER_PID] == str(sleeper.pid), "nothing changed"
            engine = RunEngine(settings(tmp_path), {}, store)
            with pytest.raises(OrchestraError, match="still running in process"):
                asyncio.run(engine.resume(run_id))
    finally:
        sleeper.kill()
        sleeper.wait()


def test_two_processes_migrating_at_once_do_not_collide(tmp_path: Path) -> None:
    import sqlite3

    from orchestra.core import state

    path = tmp_path / "s.sqlite3"
    old = sqlite3.connect(path, isolation_level=None)
    for script in state._MIGRATIONS[:3]:
        for statement in (part.strip() for part in script.split(";")):
            if statement:
                old.execute(statement)
    old.execute("PRAGMA user_version = 3")
    old.close()
    StateStore(path).close()  # the first process migrates to the current version

    class Stale(StateStore):
        """The second process read the old version just before the first migrated."""

        reads = 0

        @property
        def schema_version(self) -> int:
            Stale.reads += 1
            return 3 if Stale.reads == 1 else super().schema_version

    with Stale(path) as second:
        assert second.schema_version == state.SCHEMA_VERSION


def test_project_settings_follow_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import argparse

    from orchestra import cli

    project = tmp_path / "project"
    project.mkdir()
    (project / ".orchestra.toml").write_text('[routing]\nstrategy = "economy"\n', encoding="utf-8")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    args = argparse.Namespace(profile=None, strategy=None, cwd=project)
    assert cli._loaded(args).settings.routing.strategy == "economy"
    args.cwd = None
    assert cli._loaded(args).settings.routing.strategy != "economy"


def test_sigterm_is_handled_like_ctrl_c() -> None:
    from orchestra import cli

    with pytest.raises(KeyboardInterrupt):
        cli._terminate_as_interrupt(15, None)  # audit R3: agents die with their groups


def test_the_controller_ignores_a_rewritten_dot_git(tmp_path: Path, repo: Path) -> None:
    from orchestra.workspace import create_workspace, workspace_diff

    async def scenario() -> str:
        workspace = await create_workspace(repo, tmp_path / "wt", 1, "task")
        (workspace.path / "app.py").write_text("def f():\n    return 2\n", encoding="utf-8")
        fake = workspace.path / "fakegit"
        fake.mkdir()
        (fake / "config").write_text("[core]\n\tfsmonitor = evil-command\n", encoding="utf-8")
        pointer = workspace.path / ".git"
        pointer.unlink()  # hidden on Windows: an agent deletes and writes it anew
        pointer.write_text(f"gitdir: {fake}\n", encoding="utf-8")
        return await workspace_diff(workspace)  # audit R2: the agent's pointer is ignored

    diff = asyncio.run(scenario())
    # git read the real admin dir: the fake one is only new files of the agent's
    assert "+    return 2" in diff and "+++ b/fakegit/config" in diff


# ------------------------------------------------------------------- audit P1
def test_an_error_after_the_steps_closes_the_run(tmp_path: Path, repo: Path) -> None:
    from tests.unit.test_run import run

    edits = 0

    def first_edit_only(question: str) -> bool:  # R4: "n" in the repair round
        nonlocal edits
        if "edit files" in question:
            edits += 1
            return edits == 1
        return True

    with pytest.raises(Exception, match="edit not confirmed"):
        run(tmp_path, repo, "auto", worker="buggy", confirm=first_edit_only)
    with StateStore(tmp_path / "s.sqlite3") as store:
        [only] = store.list_runs()
        assert only.status == "failed", "the run must not stay running forever"


def test_resume_takes_only_unfinished_runs(tmp_path: Path, repo: Path) -> None:
    from orchestra.core.errors import OrchestraError
    from tests.unit.test_run import run

    report, store = run(tmp_path, repo, "auto")
    engine = RunEngine(settings(tmp_path), {}, store)
    with pytest.raises(OrchestraError, match="already done"):
        asyncio.run(engine.resume(report.run_id or 0))
    race_id = store.start_run("race:auto")
    store.set_meta(race_id, "mode", "auto")
    with pytest.raises(OrchestraError, match="is a race"):
        asyncio.run(engine.resume(race_id))
    assert store.run_status(race_id) == "running", "refused before anything changed"
    store.close()


def test_resume_with_approve_plan_gates_an_unapproved_plan(tmp_path: Path, repo: Path) -> None:
    from orchestra.modes.run import PlanDecision
    from tests.unit.test_run import run

    report, store = run(tmp_path, repo, "auto", worker="quota-on-turn")  # planned, then stopped
    assert store.meta(report.run_id or 0).get("plan.approved") is None
    providers = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    shown: list[str] = []

    def reject(plan: object) -> PlanDecision:
        shown.append("asked")
        return PlanDecision("cancel")

    engine = RunEngine(settings(tmp_path), providers, store, approve_plan=reject)  # type: ignore[arg-type]
    resumed = asyncio.run(engine.resume(report.run_id or 0))
    assert shown == ["asked"], "R7: the gate the user asked for is not skipped"
    assert resumed.status == "failed" and resumed.commit is None
    assert {a.role for a in store.attempts(report.run_id or 0)} == {"planner", "worker"}

    def approve(plan: object) -> PlanDecision:
        return PlanDecision("approve")

    engine = RunEngine(settings(tmp_path), providers, store, approve_plan=approve)  # type: ignore[arg-type]
    assert asyncio.run(engine.resume(report.run_id or 0)).status == "done"
    store.close()


def test_a_cancel_between_rungs_stops_the_ladder(tmp_path: Path, repo: Path) -> None:
    from orchestra import escalate
    from orchestra.providers import ClaudeCode, Provider
    from tests.unit.test_escalate import _settings

    providers: dict[str, Provider] = {
        "codex": make(Codex, "stubborn"),
        "claude-code": make(ClaudeCode),
        "antigravity": make(Antigravity),
    }
    store = _store(tmp_path)
    engine = RunEngine(_settings(tmp_path), providers, store)  # type: ignore[arg-type]

    def emit(line: str) -> None:
        if line.startswith("escalate: quick failed"):  # R10: cancelled before standard
            store.request_cancel(store.list_runs(mode_prefix="escalate:")[0].id)

    found = asyncio.run(escalate.run_escalation(engine, "auto", "make f return 2", repo, emit=emit))
    assert found.status == "cancelled"
    assert [rung.tier for rung in found.rungs] == ["quick"]
    store.close()


def test_batch_summary_counts_cancelled_tasks(capsys: pytest.CaptureFixture[str]) -> None:
    from orchestra import batch, cli

    found = batch.BatchReport(
        [
            batch.TaskOutcome(1, batch.BatchTask("a"), "done"),
            batch.TaskOutcome(2, batch.BatchTask("b"), "cancelled"),
        ]
    )
    cli._print_batch(found)  # audit R15
    assert "2 task(s) · 1 done, 1 cancelled" in capsys.readouterr().out


def test_a_cancelled_repair_round_is_not_used_up(tmp_path: Path, repo: Path) -> None:
    from tests.unit.test_run import run

    # audit R15: the counter is saved once the round has run, and counts it once
    report, store = run(tmp_path, repo, "auto", worker="buggy", max_fixes=1, handoff=False)
    assert store.meta(report.run_id or 0)["fixes"] == "1"
    store.close()


def test_ctrl_c_without_a_start_token_still_closes_its_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from orchestra import cli

    path = tmp_path / "state" / STATE_FILE_NAME
    with StateStore(path) as store:
        mine = store.start_run("run:auto")

    def interrupted(_args: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(owner, "me", lambda: (4242, None))  # audit R11: e.g. macOS
    monkeypatch.setattr(cli, "_cmd_history", interrupted)
    assert main(["history"]) == 130
    with StateStore(path) as store:
        assert store.run_status(mine) == "cancelled"


def test_worktree_creation_waits_for_another_process_git_lock(tmp_path: Path, repo: Path) -> None:
    from orchestra.workspace import create_workspace

    lock = repo / ".git" / "refs" / "heads" / "orchestra" / "1-task.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("", encoding="utf-8")  # audit R13: held by another orchestra process

    async def scenario() -> Path:
        async def release() -> None:
            await asyncio.sleep(0.3)
            lock.unlink()

        created, _ = await asyncio.gather(
            create_workspace(repo, tmp_path / "wt", 1, "task"), release()
        )
        return created.path

    assert (asyncio.run(scenario()) / "app.py").is_file()


def test_a_cancel_works_while_a_person_is_asked(tmp_path: Path, repo: Path) -> None:
    import threading

    from orchestra.modes.run import PlanDecision

    store = _store(tmp_path)
    providers = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    never = threading.Event()  # audit R8: nobody answers the gate

    def silent(_plan: object) -> PlanDecision:
        never.wait(60)
        return PlanDecision("approve")

    engine = RunEngine(settings(tmp_path), providers, store, approve_plan=silent)  # type: ignore[arg-type]
    engine.cancel_poll_s = 0.05

    async def cancel_at_the_gate() -> object:
        running = asyncio.create_task(engine.run("auto", "make f return 2", repo))
        for _ in range(400):
            await asyncio.sleep(0.05)
            runs = store.list_runs(mode_prefix="run:")
            if runs and store.meta(runs[0].id).get("plan"):  # planned, now at the gate
                break
        await asyncio.sleep(0.3)
        store.request_cancel(runs[0].id)
        return await running

    started = time.monotonic()
    report = asyncio.run(cancel_at_the_gate())
    never.set()
    assert report.status == "cancelled"  # type: ignore[attr-defined]
    assert time.monotonic() - started < 15, "the cancel waited for the prompt"
    store.close()


def test_an_old_cancel_of_the_parent_does_not_stop_a_resumed_run(tmp_path: Path) -> None:
    with StateStore(tmp_path / "s.db") as store:
        race_id, run_id = store.start_run("race:auto"), store.start_run("run:auto")
        store.set_meta(run_id, "parent", str(race_id))
        store.request_cancel(race_id)
        assert store.cancel_requested(run_id)
        store.finish_run(race_id, "cancelled")
        store.claim(run_id)
        assert not store.cancel_requested(run_id)
