"""Defects that the review of phase 17 found, each as a test that failed before its repair."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from orchestra import autoroute, originals, project, service
from orchestra.checks import Check, Failure
from orchestra.core.config import Settings
from orchestra.core.errors import NoAgentError, OrchestraError
from orchestra.core.models import QuotaSnapshot, QuotaWindow
from orchestra.core.state import OWNER_PID, OWNER_STARTED, StateStore
from orchestra.guard import Change
from orchestra.modes.run import RunEngine
from orchestra.providers import Antigravity, ClaudeCode, Codex
from orchestra.providers.claude_code import write_usage
from orchestra.roles import RoleSpec
from orchestra.routing.pools import assess
from orchestra.workspace import Workspace, tree_entries, verify, workspace_tree
from tests.unit.test_failover import agents
from tests.unit.test_failover import run as run_agents
from tests.unit.test_failover import settings as failover_settings
from tests.unit.test_project import INSTALL, commit, go, profile
from tests.unit.test_providers_fake import make as fake
from tests.unit.test_run import git, make, repo

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

__all__ = ["repo"]  # the fixture

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


def write(root: Path, **files: str) -> None:
    for name, text in files.items():
        (root / f"{name}.py").write_text(text, encoding="utf-8")


# ------------------------------------------------------------ what pytest says
def test_exit_0_does_not_outweigh_a_failed_test(tmp_path: Path) -> None:
    hook = "def pytest_sessionfinish(session):\n    session.exitstatus = 0\n"
    write(
        tmp_path, conftest=hook, test_a="def test_a():\n    pass\n\ndef test_b():\n    assert 0\n"
    )
    result = asyncio.run(verify(tmp_path, [PYTEST], timeout_s=60))
    assert not result.passed and [x.test for x in result.failures] == ["test_a.py::test_b"]


def test_a_test_that_skips_the_second_time_is_not_unstable(tmp_path: Path) -> None:
    root = tmp_path / "p"
    root.mkdir()
    seen = tmp_path / "seen"
    write(
        root,
        test_a=(
            "import pathlib, pytest\n\n"
            f"SEEN = pathlib.Path({str(seen)!r})\n\n"
            "def test_a():\n    first = not SEEN.exists()\n    SEEN.touch()\n"
            "    assert not first\n\n"
            "def test_b():\n    if len(SEEN.with_name('b').read_text() if "
            "SEEN.with_name('b').exists() else '') > 0:\n        pytest.skip()\n"
            "    SEEN.with_name('b').write_text('x')\n    assert 0\n"
        ),
    )
    result = asyncio.run(verify(root, [PYTEST], timeout_s=60))
    assert not result.passed and not result.flaky


def test_a_settings_file_behind_dots_is_named_too() -> None:
    check = Check(("python", "-m", "pytest", "-c", "cfg/../ci.ini"))
    changes = [Change("ci.ini", b"old", b"new")]
    assert originals.find(changes, {"ci.ini"}, [check]).paths == ("ci.ini",)


def test_the_same_test_in_another_folder_is_another_test() -> None:
    api = Failure.of("tests/test_a.py::test_x", "api/tests/test_a.py", "assert 0")
    web = Failure.of("tests/test_a.py::test_x", "web/tests/test_a.py", "assert 0")
    assert api.same_as(api) and not api.same_as(web)


def test_a_broken_neighbour_is_no_reproduction(tmp_path: Path, repo: Path) -> None:
    # pytest cannot even collect the tests: exit code 2, and nothing is known about the new one
    commit(repo, {"app.py": "def f():\n    return 2\n", "test_old.py": "import nothing_there\n"})
    report, _ = go(tmp_path, repo, profile(tmp_path, repo, commands=[PYTEST]), mode="fix")
    assert report.status == "failed"
    assert "NOT reproduced" in report.steps[-1].detail


def test_an_old_failure_of_an_earlier_round_is_no_excuse(tmp_path: Path, repo: Path) -> None:
    """Round 1 leaves an old failure as it is; after the critic's objection the worker guts that
    test and everything is green."""
    good = "import app\n\ndef test_g():\n    assert app.f() < 9\n"
    commit(repo, {"test_app.py": "def test_f():\n    assert 'old' == 'x'\n", "test_g.py": good})
    providers = agents(tmp_path, codex="solve,cheat-weaken", agy="ok", claude="findings,ok")
    config = failover_settings(tmp_path, commands=[PYTEST])
    report, _ = run_agents(tmp_path, repo, providers, config=config)
    assert report.status == "done", report.steps
    assert report.proof == "tests-changed", report.notes


# -------------------------------------------------------------------- failover
def test_agents_do_not_take_turns_for_ever(tmp_path: Path, repo: Path) -> None:
    providers = agents(tmp_path, codex="lazy", claude="lazy")
    providers |= agents(tmp_path, timeout_s=2, agy="ok,hang")
    report, calls = run_agents(tmp_path, repo, providers)
    assert report.status == "failed"
    workers = [who for role, who, _ in calls if role == "worker"]
    assert workers[:3] == ["codex", "codex", "antigravity"]
    assert len(workers) <= 6 and workers.count("codex") == 2, workers


def test_the_last_vendor_works_and_the_first_one_reviews(tmp_path: Path, repo: Path) -> None:
    providers = agents(tmp_path, codex="lazy,lazy,ok", claude="solve")
    providers |= agents(tmp_path, timeout_s=2, agy="ok,hang")
    report, _ = run_agents(tmp_path, repo, providers)
    assert report.status == "done", report.steps
    assert report.roles["worker"].startswith("claude")
    assert report.roles["critic"].startswith("codex")


def test_half_done_edits_are_undone_before_another_agent_starts(tmp_path: Path, repo: Path) -> None:
    providers = agents(tmp_path, codex="half", agy="ok,lazy", claude="ok")
    report, _ = run_agents(tmp_path, repo, providers)
    assert report.status == "failed", "the second worker did nothing: half an edit is not its work"
    assert not (Path(report.worktree or "") / "half.py").exists()


def test_resume_does_not_use_a_pool_that_was_closed_meanwhile(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = failover_settings(tmp_path)
    failing = agents(tmp_path, codex="quota", agy="ok", claude="ok")
    with StateStore(tmp_path / "s.sqlite3") as store:
        report = asyncio.run(
            RunEngine(config, failing, store).run("auto", "make f return 2", repo, handoff=False)
        )
        assert report.status == "failed"
        full = QuotaSnapshot(
            provider="codex",
            pool="codex",
            source="test",
            windows=(QuotaWindow(kind="5h", used_fraction=0.99),),
        )
        again = agents(tmp_path / "again", codex="solve", agy="ok,solve", claude="ok")
        (tmp_path / "again").mkdir()
        monkeypatch.setattr(again["codex"], "quota_report", AsyncMock(return_value=([full], [])))
        with pytest.raises(NoAgentError, match="blocked"):  # the worker must not change here
            asyncio.run(RunEngine(config, again, store).resume(report.run_id or 0))
        store.set_meta(report.run_id or 0, "handoff.allowed", "1")
        resumed = asyncio.run(RunEngine(config, again, store).resume(report.run_id or 0))
    assert resumed.status == "done", resumed.steps
    assert resumed.roles["worker"].startswith("antigravity")


# ------------------------------------------------------------- private files
def test_a_private_file_leaves_the_index_again(repo: Path) -> None:
    (repo / ".env").write_text("SECRET=1", encoding="utf-8")
    git(repo, "add", "-f", ".env")  # an agent, or a setup
    base = git(repo, "rev-parse", "HEAD")
    space = Workspace(repo, repo, "main", base, repo / ".git", private=(".env",))
    tree = asyncio.run(workspace_tree(space))
    assert ".env" not in asyncio.run(tree_entries(space, tree))


def test_a_link_is_not_copied(tmp_path: Path, repo: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "key.txt").write_text("secret", encoding="utf-8")
    link = repo / "data"
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)
    space = Workspace(repo, tmp_path / "w", "main", "x")
    for name in ("data", "data/key.txt"):
        with pytest.raises(OrchestraError, match=r"link|leads out"):
            project.bring(space, [name], tmp_path / "w")


def test_what_was_copied_once_stays_private(tmp_path: Path, repo: Path) -> None:
    commit(repo, {".gitignore": "prompts.log\n", "test_app.py": "def test_a(): pass\n"})
    (repo / ".env").write_text("PASSWORD=simple", encoding="utf-8")
    bad = [sys.executable, "-c", "raise SystemExit('no network')"]
    first = profile(tmp_path, repo, commands=[PYTEST], copy=[".env"], setup=[bad])
    with pytest.raises(OrchestraError, match="no network"):
        go(tmp_path, repo, first)
    providers: Any = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(profile(tmp_path, repo, commands=[PYTEST]), providers, store)
        report = asyncio.run(engine.resume(store.list_runs()[0].id))
    assert report.status == "done", report.steps
    assert (Path(report.worktree or "") / ".env").is_file(), "still there from the first try"
    assert git(repo, "show", "--name-only", "--format=", report.branch or "").split() == ["app.py"]


def test_a_failed_setup_leaves_no_edits_behind(tmp_path: Path, repo: Path) -> None:
    commit(repo, {".gitignore": "prompts.log\ninstalled/\n", "test_app.py": "def test_a(): pass\n"})
    bad = "open('app.py', 'a').write('# setup'); open('new.txt', 'w'); raise SystemExit('broken')"
    first = profile(tmp_path, repo, commands=[PYTEST], setup=[[sys.executable, "-c", bad]])
    with pytest.raises(OrchestraError, match="broken"):
        go(tmp_path, repo, first)
    good = profile(
        tmp_path,
        repo,
        commands=[PYTEST],
        setup=[[sys.executable, "-c", INSTALL, str(tmp_path / "log")]],
    )
    providers: Any = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    with StateStore(tmp_path / "s.sqlite3") as store:
        report = asyncio.run(RunEngine(good, providers, store).resume(store.list_runs()[0].id))
    assert report.status == "done", report.steps
    assert git(repo, "show", "--name-only", "--format=", report.branch or "").split() == ["app.py"]
    assert "# setup" not in git(repo, "show", f"{report.branch}:app.py")


def test_a_long_setup_can_be_cancelled(tmp_path: Path, repo: Path) -> None:
    slow = [sys.executable, "-c", "import time; time.sleep(60)"]
    config = profile(tmp_path, repo, commands=[PYTEST], setup=[slow])
    providers: Any = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}

    async def main(store: StateStore) -> Any:
        engine = RunEngine(config, providers, store)
        engine.cancel_poll_s = 0.1
        task = asyncio.create_task(engine.run("auto", "x", repo))
        while not store.list_runs() or "worktree" not in store.meta(store.list_runs()[0].id):
            await asyncio.sleep(0.05)
        store.request_cancel(store.list_runs()[0].id)
        return await task

    started = time.monotonic()
    with StateStore(tmp_path / "s.sqlite3") as store:
        report = asyncio.run(main(store))
    assert report.status == "cancelled" and time.monotonic() - started < 40


def test_confirm_asks_before_the_setup(tmp_path: Path, repo: Path) -> None:
    log = tmp_path / "log"
    setup = [[sys.executable, "-c", INSTALL, str(log)]]
    config = profile(tmp_path, repo, commands=[PYTEST], setup=setup)
    providers: Any = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    asked: list[str] = []

    def no(question: str) -> bool:
        asked.append(question)
        return False

    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(config, providers, store, confirm=no)
        with pytest.raises(OrchestraError, match="not confirmed"):
            asyncio.run(engine.run("auto", "x", repo))
    assert "setup" in asked[0] and not log.exists()


def test_a_wrong_copy_list_stops_a_race_before_its_planner(tmp_path: Path, repo: Path) -> None:
    from orchestra import race

    config = profile(tmp_path, repo, commands=[PYTEST], copy=["missing.env"])
    providers: Any = {
        "codex": make(Codex, "solve"),
        "claude-code": make(ClaudeCode, "solve"),
        "antigravity": make(Antigravity),
    }
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(config, providers, store)
        racers = [RoleSpec("codex"), RoleSpec("claude-code")]
        found = asyncio.run(race.run_race(engine, "auto", "x", repo, racers))
        assert found.status == "failed"
        assert not [a for run in store.list_runs() for a in store.attempts(run.id)]


# ----------------------------------------------------------------------- quota
def snapshot(provider: Any, used: float, age: timedelta, **more: Any) -> QuotaSnapshot:
    now = datetime.now(UTC)
    window = QuotaWindow(kind="5h", used_fraction=used, resets_at=now + timedelta(hours=2))
    return QuotaSnapshot(
        provider=provider,
        pool="claude" if provider == "claude-code" else provider,
        observed_at=now - age,
        windows=(window,),
        source="test",
        **more,
    )


def pools(provider: Any, store: StateStore, config: Settings | None = None) -> dict[Any, Any]:
    found = autoroute.pool_views(config or Settings(), {provider.name: provider}, store)
    return asyncio.run(found)


def test_paid_credits_count_even_without_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex = fake(Codex)
    empty = QuotaSnapshot(provider="codex", pool="codex", source="t", windows=())
    monkeypatch.setattr(codex, "quota_report", AsyncMock(return_value=([empty], ["has credits"])))
    with StateStore(tmp_path / "s.db") as store:
        store.record_quota(snapshot("codex", 0.1, timedelta(minutes=5)))
        [pool] = pools(codex, store).values()
    assert pool.state == "blocked" and "has credits" in pool.reason


def test_a_stored_reading_does_not_get_another_15_minutes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex = fake(Codex, "quota")
    with StateStore(tmp_path / "s.db") as store, service.command_quota():

        async def main() -> list[str]:
            store.record_quota(snapshot("codex", 0.1, timedelta(minutes=14, seconds=58)))
            states = []
            for _ in range(2):
                views = await autoroute.pool_views(Settings(), {"codex": codex}, store)
                states.append(views["codex", "codex"].state)
                await asyncio.sleep(2.5)
            return states

        assert asyncio.run(main()) == ["normal", "blocked"]


def test_paid_usage_does_not_lift_the_reserve() -> None:
    full = snapshot("codex", 1.0, timedelta(0))
    routing = Settings().routing
    found = assess("codex", "codex", full, routing, reserve=0.4, allow_paid=True)
    assert found.state == "blocked" and "kept for you" in found.reason
    assert assess("codex", "codex", full, routing, allow_paid=True).state == "save"


def test_an_idle_session_does_not_overwrite_a_newer_reading(tmp_path: Path) -> None:
    path = tmp_path / "usage.json"
    reset = int(time.time()) + 3600
    write_usage(path, {"five_hour": {"used_percentage": 95, "resets_at": reset}})
    write_usage(path, {"five_hour": {"used_percentage": 10, "resets_at": reset}})
    assert json.loads(path.read_text("utf8"))["five_hour"]["used_percentage"] == 95
    write_usage(path, {"five_hour": {"used_percentage": 3, "resets_at": reset + 18_000}})
    assert json.loads(path.read_text("utf8"))["five_hour"]["used_percentage"] == 3
    claude = fake(ClaudeCode, usage_file=path)
    with StateStore(tmp_path / "s.db") as store:
        newer = snapshot("claude-code", 0.8, timedelta(minutes=1))
        window = newer.windows[0].model_copy(
            update={"resets_at": datetime.fromtimestamp(reset + 18_000, UTC)}
        )
        store.record_quota(newer.model_copy(update={"windows": (window,)}))
        [pool] = pools(claude, store).values()
    assert pool.used_5h == 0.8, "a run saw more than the status line"


def test_claude_is_not_closed_by_a_question_nobody_can_answer(tmp_path: Path) -> None:
    path = tmp_path / "usage.json"
    write_usage(path, {"five_hour": {"used_percentage": 5, "resets_at": int(time.time()) + 3600}})
    paid = fake(ClaudeCode, usage_file=path, allow_paid=True)
    with StateStore(tmp_path / "s.db") as store:
        allowed = Settings.model_validate({"providers": {"claude_code": {"allow_paid": True}}})
        assert pools(paid, store, allowed)
        path.unlink()
        [pool] = pools(fake(ClaudeCode, usage_file=path), store).values()
    assert pool.state != "blocked", pool.reason


def test_a_chatty_app_server_does_not_hold_the_quota_for_ever(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orchestra.providers import codex as module

    class Session:
        stderr_text = ""

        async def send_line(self, _line: bytes) -> None: ...

        async def read_line(self, _timeout: float) -> bytes:
            await asyncio.sleep(0.01)
            return b'{"method": "skills/changed"}\n'

    monkeypatch.setattr(module, "_RPC_TIMEOUT_S", 0.2)
    with pytest.raises(OrchestraError, match="no reply"):
        asyncio.run(asyncio.wait_for(module._rpc(Session(), 1, "initialize", None), 5))  # type: ignore[arg-type]


# --------------------------------------------------------------- owners, runs
def test_a_run_that_was_taken_over_is_not_reaped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from orchestra.application import monitoring
    from orchestra.core import owner

    with StateStore(tmp_path / "s.db") as store:
        run = store.start_run("run:auto")
        store.set_meta(run, OWNER_PID, "999999")
        store.set_meta(run, OWNER_STARTED, "gone")

        def alive(_pid: int, _token: str | None) -> bool:
            store.set_meta(run, OWNER_PID, "4242")  # `--resume` right after the look
            store.set_meta(run, OWNER_STARTED, "new")
            return False

        monkeypatch.setattr(owner, "alive", alive)
        assert not monitoring.reap_dead(store, run)
        assert store.run_status(run) == "running"
