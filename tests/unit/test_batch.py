"""``orchestra batch`` / ``run --parallel``: task files, the scheduler, parking, load."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from orchestra import batch
from orchestra.cli import main
from orchestra.core.config import Settings
from orchestra.core.errors import NoAgentError, OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes.run import RunEngine, RunReport
from orchestra.providers import Antigravity, Codex
from orchestra.routing.load import BUSY_PENALTY, ProviderLoad
from orchestra.routing.router import Router
from tests.unit.test_run import FAKE, git, make, repo, settings

__all__ = ["repo"]  # the fixture, re-used from test_run

MODES = ("auto", "fix", "docs")


# ------------------------------------------------------------------ task files
def test_text_file_one_task_per_line() -> None:
    text = "# my tasks\n\nfix: the crash in app.py\nNote: keep the API\n  docs: explain f  \n"
    assert batch.parse_tasks(text, modes=MODES) == [
        batch.BatchTask("the crash in app.py", "fix"),
        batch.BatchTask("Note: keep the API"),  # not a mode: the whole line is the task
        batch.BatchTask("explain f", "docs"),
    ]
    assert batch.parse_tasks("see http://x.y/z", modes=MODES) == [
        batch.BatchTask("see http://x.y/z")
    ]


def test_toml_file() -> None:
    text = '[[task]]\ntask = """two\nlines"""\nmode = "fix"\n\n[[task]]\ntask = "b"\n'
    assert batch.parse_tasks(text, toml=True) == [
        batch.BatchTask("two\nlines", "fix"),
        batch.BatchTask("b"),
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[[task]\n", "not valid TOML"),
        ('task = "x"\n', r"use \[\[task\]\]"),
        ('[[task]]\ntask = "x"\nmodel = "y"\n', "unknown key"),
        ('[[task]]\ntask = "  "\n', "non-empty"),
        ('[[task]]\ntask = "x"\nmode = 3\n', "must be a string"),
        ("task = [1]\n", "not a table"),
    ],
)
def test_bad_toml_is_explained(text: str, message: str) -> None:
    with pytest.raises(OrchestraError, match=message):
        batch.parse_tasks(text, toml=True)


def test_load_tasks(tmp_path: Path) -> None:
    good = tmp_path / "tasks.txt"
    good.write_bytes("﻿почини тест\n".encode())  # Notepad's BOM
    assert batch.load_tasks(good) == [batch.BatchTask("почини тест")]
    empty = tmp_path / "empty.toml"
    empty.write_text("# nothing\n", encoding="utf-8")
    with pytest.raises(OrchestraError, match="no tasks"):
        batch.load_tasks(empty)
    with pytest.raises(OrchestraError, match="cannot read"):
        batch.load_tasks(tmp_path / "missing.txt")
    latin = tmp_path / "latin.txt"
    latin.write_bytes(b"caf\xe9\n")
    with pytest.raises(OrchestraError, match="not UTF-8"):
        batch.load_tasks(latin)


# ------------------------------------------------------------------ scheduler
def _report(task: batch.BatchTask, status: str = "done") -> RunReport:
    return RunReport(1, task.mode or "auto", task.task, status)


def test_batch_crash_is_local() -> None:
    async def run_one(index: int, task: batch.BatchTask) -> RunReport:
        if index == 1:
            raise ValueError
        if index == 2:
            raise RuntimeError("bad input\nmore details")
        return _report(task)

    found = asyncio.run(batch.run_batch(batch.parse_tasks("a\nb\nc"), run_one, parallel=2))
    first, second, third = found.outcomes
    assert first.status == "error" and first.error == "ValueError"
    assert second.status == "error" and second.error
    assert second.error.startswith("RuntimeError: bad input")
    assert len(second.error.splitlines()) == 1
    assert third.status == "done"


def test_batch_propagates_cancellation() -> None:
    async def cancel(index: int, task: batch.BatchTask) -> RunReport:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(batch.run_batch([batch.BatchTask("a")], cancel))


def test_at_most_n_tasks_run_at_once_and_order_is_kept() -> None:
    tasks = [batch.BatchTask(f"t{n}") for n in range(7)]
    running, peak = 0, 0

    async def run_one(index: int, task: batch.BatchTask) -> RunReport:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01 * (7 - index))  # later tasks finish first
        running -= 1
        return _report(task, "failed" if index == 3 else "done")

    found = asyncio.run(batch.run_batch(tasks, run_one, parallel=3))
    assert peak == 3
    assert [o.task.task for o in found.outcomes] == [t.task for t in tasks]
    assert [o.status for o in found.outcomes].count("failed") == 1
    assert found.outcomes[2].status == "failed" and not found.ok
    assert found.count("done") == 6


def test_parallel_bounds() -> None:
    async def never(_index: int, _task: batch.BatchTask) -> RunReport:
        raise AssertionError

    for bad in (0, batch.MAX_PARALLEL + 1):
        with pytest.raises(OrchestraError, match="between 1 and"):
            asyncio.run(batch.run_batch([batch.BatchTask("x")], never, parallel=bad))


def test_no_quota_parks_the_rest_instead_of_paying() -> None:
    tasks = [batch.BatchTask(name) for name in ("a", "b", "c", "d")]
    started: list[str] = []
    lines: list[str] = []

    async def run_one(_index: int, task: batch.BatchTask) -> RunReport:
        started.append(task.task)
        if task.task == "b":
            raise NoAgentError("every pool is blocked", parked=True)
        if task.task == "a":
            raise NoAgentError("codex not enabled")  # not quota: just this task fails
        return _report(task)

    found = asyncio.run(batch.run_batch(tasks, run_one, parallel=1, emit=lines.append))
    assert started == ["a", "b"], "nothing may start once quota is gone"
    assert [o.status for o in found.outcomes] == ["error", "parked", "parked", "parked"]
    assert found.outcomes[1].error == "every pool is blocked"
    assert found.outcomes[2].error is None
    assert any(line.startswith("#2 parked") for line in lines)


def test_one_broken_task_does_not_stop_the_batch() -> None:
    async def run_one(index: int, task: batch.BatchTask) -> RunReport:
        if index == 1:
            raise OrchestraError("not a git repository")
        return _report(task)

    tasks = [batch.BatchTask("a"), batch.BatchTask("b")]
    found = asyncio.run(batch.run_batch(tasks, run_one, parallel=2))
    assert [o.status for o in found.outcomes] == ["error", "done"]
    assert found.outcomes[0].error == "not a git repository"


# ------------------------------------------------------------------ load
def test_provider_load_counts_running_tasks() -> None:
    load = ProviderLoad()
    with load.hold(["codex", "codex", "antigravity"]):
        assert load.count("codex") == 1, "one task counts once per provider"
        with load.hold(["codex"]):
            assert load.penalty("codex") == 2 * BUSY_PENALTY
        assert load.count("antigravity") == 1
    assert load.count("codex") == load.count("antigravity") == 0


def test_busy_provider_ranks_lower() -> None:
    config = Settings.model_validate(
        {"routing": {"tiers": {"standard": ["codex", "agy"]}}, "roles": {"worker": "auto"}}
    )
    load = ProviderLoad()
    router = Router(config, {}, available={"codex", "antigravity"}, load=load)
    idle = router.decide("worker")
    assert idle.chosen is not None and idle.chosen.role.provider == "codex"
    with load.hold(["codex"]), load.hold(["codex"]):
        busy = router.decide("worker")
    assert busy.chosen is not None and busy.chosen.role.provider == "antigravity"
    codex = next(r for r in busy.ranked if r.role.provider == "codex")
    idle_codex = next(r for r in idle.ranked if r.role.provider == "codex")
    assert codex.score == pytest.approx(idle_codex.score - 2 * BUSY_PENALTY)
    assert "busy: 2 task(s) running" in codex.reasons


# ------------------------------------------------------------------ end to end
def test_parallel_runs_get_their_own_worktrees(tmp_path: Path, repo: Path) -> None:
    providers = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity, "ok")}
    load = ProviderLoad()
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(settings(tmp_path), providers, store, load=load)
        tasks = [batch.BatchTask(f"make f return 2, try {n}") for n in range(3)]

        async def run_one(_index: int, task: batch.BatchTask) -> RunReport:
            return await engine.run(task.mode or "auto", task.task, repo)

        found = asyncio.run(batch.run_batch(tasks, run_one, parallel=3))
        assert found.ok, [(o.status, o.error, o.report and o.report.steps) for o in found.outcomes]
        reports = [o.report for o in found.outcomes if o.report]
        assert len({r.run_id for r in reports}) == 3
        assert len({r.worktree for r in reports}) == 3
        for report in reports:
            assert store.run_status(report.run_id or 0) == "done"
            assert report.branch and git(repo, "rev-parse", "--verify", report.branch)
        assert load.count("codex") == 0, "load released after the runs"
    assert (repo / "app.py").read_text(encoding="utf-8").endswith("return 1\n")


def _write_config(tmp_path: Path) -> None:
    lines = [f'state_dir = "{(tmp_path / "state").as_posix()}"']
    for section, binary in (
        ("claude_code", "claude"),
        ("codex", "codex"),
        ("antigravity", "agy"),
        ("copilot", "copilot"),
        ("opencode", "opencode"),
    ):
        lines += [
            f"[providers.{section}]",
            f"executable = ['{sys.executable}', '{FAKE}', '{binary}', 'solve']",
        ]
    lines += ["[roles]", 'worker = "codex"', 'critic = "agy"']
    config_file = tmp_path / "config" / "config.toml"
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


CHECK = f'"{sys.executable}" -c "import app,sys; sys.exit(0 if app.f()==2 else 1)"'


def test_cli_batch(tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write_config(tmp_path)
    tasks = tmp_path / "tasks.txt"
    tasks.write_text("# two tasks\nmake f return 2\ndocs: describe f\n", encoding="utf-8")
    base = ["batch", str(tasks), "--cwd", str(repo), "--verify", CHECK]
    assert main([*base, "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "=== batch · 2 task(s) · 2 dry-run" in out
    code = main([*base, "--parallel", "2", "--json"])
    found = json.loads(capsys.readouterr().out)
    assert code == 0, found
    assert [item["status"] for item in found] == ["done", "done"]
    assert [item["mode"] for item in found] == ["auto", "docs"]
    assert len({item["branch"] for item in found}) == 2


def test_cli_run_with_several_tasks(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(tmp_path)
    base = ["run", "--cwd", str(repo), "--verify", CHECK]
    code = main([*base, "--parallel", "2", "-t", "make f return 2", "-t", "again", "--dry-run"])
    assert code == 0
    captured = capsys.readouterr()
    assert "2 dry-run" in captured.out
    assert "#1 start" in captured.err and "#2 start" in captured.err
    assert main([*base, "--parallel", "2"]) == 2
    assert "--parallel needs tasks" in capsys.readouterr().err
    assert main([*base, "--confirm", "-t", "x"]) == 2
    assert "--confirm works with one task" in capsys.readouterr().err


def test_cli_batch_refuses_unknown_mode_before_starting(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(tmp_path)
    tasks = tmp_path / "tasks.toml"
    tasks.write_text('[[task]]\ntask = "x"\nmode = "nope"\n', encoding="utf-8")
    assert main(["batch", str(tasks), "--cwd", str(repo)]) == 2
    assert "unknown mode 'nope'" in capsys.readouterr().err
    assert not (tmp_path / "state" / "worktrees").exists()


def test_no_task_starts_after_a_stop() -> None:
    started: list[int] = []

    async def one(index: int, task: batch.BatchTask) -> RunReport:
        started.append(index)
        return RunReport(index, "auto", task.task, "cancelled")

    tasks = [batch.BatchTask("a"), batch.BatchTask("b"), batch.BatchTask("c")]
    found = asyncio.run(batch.run_batch(tasks, one, stopped=lambda: bool(started)))
    assert started == [1] and found.count("cancelled") == 3
