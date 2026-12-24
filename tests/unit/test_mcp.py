"""``orchestra mcp``: the tools on the application layer and the server on the SDK."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra import autoroute, cli, service
from orchestra.application import monitoring
from orchestra.core import owner, terminal
from orchestra.core.env import DEPTH_VAR
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.mcp import tools
from orchestra.mcp.tools import Workspace
from orchestra.roles import RoleSpec
from orchestra.routing.router import Ranked, RouteDecision

FAKE = Path(__file__).resolve().parent.parent / "helpers" / "fake_cli.py"
_BINARIES = {"claude_code": "claude", "codex": "codex", "antigravity": "agy"}


def _write_fake_config(
    config_dir: Path,
    scenarios: dict[str, str] | None = None,
    *,
    disabled: tuple[str, ...] = (),
) -> None:
    """Point configured CLIs at fake_cli.py and disable copilot/opencode."""
    config_dir.mkdir(parents=True, exist_ok=True)
    chosen = {"claude_code": "ok", "codex": "ok", "antigravity": "ok", **(scenarios or {})}
    lines = [
        "[providers.copilot]",
        "enabled = false",
        "",
        "[providers.opencode]",
        "enabled = false",
    ]
    for section, binary in _BINARIES.items():
        lines.append("")
        lines.append(f"[providers.{section}]")
        if section in disabled:
            lines.append("enabled = false")
            continue
        exe = [sys.executable, str(FAKE), binary, chosen[section]]
        lines.append(f"executable = [{', '.join(json.dumps(part) for part in exe)}]")
        lines.append("timeout_s = 60")
        lines.append("idle_timeout_s = 30")
    (config_dir / "config.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def _init_repo(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    (root / "app.py").write_text("x = 1\n", encoding="utf-8")
    (root / ".gitignore").write_text("prompts.log\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "init")


async def _poll_done(space: Workspace, run_id: int, timeout_s: float = 20.0) -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        got = await tools.run_result(space, run_id)
        if got["done"]:
            return got
        await asyncio.sleep(0.05)
    raise AssertionError(f"run {run_id} did not finish within {timeout_s}s")


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No user config or state of the machine running the tests."""
    monkeypatch.setenv("ORCHESTRA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ORCHESTRA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv(DEPTH_VAR, raising=False)


# ------------------------------------------------------------------- tools


def test_workspace_resolves_the_folder(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    space = Workspace(tmp_path, profile="cheap")
    assert space.project(None).root == tmp_path.resolve()
    assert space.project("  ").root == tmp_path.resolve()
    assert space.project("sub").root == (tmp_path / "sub").resolve()
    assert space.project(str(tmp_path / "sub")).profile == "cheap"
    with pytest.raises(OrchestraError, match="not a folder"):
        space.project("missing")
    (tmp_path / "file.txt").write_text("x", encoding="utf-8")
    with pytest.raises(OrchestraError, match="not a folder"):
        space.project("file.txt")


def test_ask_returns_the_answer_and_fails_as_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    class Result:
        ok = True

    class Found:
        result = Result()

    async def ask(_settings: Any, prompt: str, cwd: Path, **kwargs: Any) -> Found:
        seen.update(kwargs, prompt=prompt, cwd=cwd)
        return Found()

    answer = {"ok": True, "type": "ask", "text": "hi", "error": None}
    monkeypatch.setattr(tools.queries, "ask", ask)
    monkeypatch.setattr(tools.views, "answer", lambda _found: dict(answer))
    space = Workspace(tmp_path)
    got = asyncio.run(tools.ask(space, "q?", tier="quick", strategy="economy"))
    assert got == {"ok": True, "text": "hi", "error": None}  # no window-only "type"
    assert (seen["prompt"], seen["cwd"], seen["tier"], seen["strategy"]) == (
        "q?",
        tmp_path.resolve(),
        "quick",
        "economy",
    )

    Result.ok = False
    answer.update(ok=False, error="rate_limit: try later")
    with pytest.raises(OrchestraError, match="rate_limit: try later"):
        asyncio.run(tools.ask(space, "q?"))


def test_council_bounds_and_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    space = Workspace(tmp_path)
    for size in (1, tools.MAX_COUNCIL + 1):
        with pytest.raises(OrchestraError, match="size must be between"):
            asyncio.run(tools.council(space, "q", size=size))

    sizes: list[int] = []

    async def council(_settings: Any, _question: str, _cwd: Path, **kwargs: Any) -> str:
        sizes.append(kwargs["size"])
        return "result"

    payload = {"ok": True, "type": "council", "members": []}
    monkeypatch.setattr(tools.queries, "council", council)
    monkeypatch.setattr(tools.views, "council", lambda _result: dict(payload))
    assert asyncio.run(tools.council(space, "q", size=4)) == {"ok": True, "members": []}
    assert sizes == [4]
    payload["ok"] = False
    with pytest.raises(OrchestraError, match="no council member answered"):
        asyncio.run(tools.council(space, "q"))


def test_review_passes_the_base_and_fails_without_a_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bases: list[str | None] = []

    async def review(_settings: Any, _cwd: Path, **kwargs: Any) -> str:
        bases.append(kwargs["base"])
        return "outcome"

    payload = {"ok": True, "type": "review", "findings": []}
    monkeypatch.setattr(tools.queries, "review", review)
    monkeypatch.setattr(tools.views, "review", lambda _outcome: dict(payload))
    space = Workspace(tmp_path)
    assert asyncio.run(tools.review(space, base="main"))["findings"] == []
    asyncio.run(tools.review(space, base=""))
    assert bases == ["main", None]
    payload["ok"] = False
    with pytest.raises(OrchestraError, match="no critic returned a review"):
        asyncio.run(tools.review(space))


def test_status_lists_the_pools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def pools(_settings: Any) -> list[str]:
        return ["a", "b"]

    monkeypatch.setattr(tools.app_status, "pools", pools)
    monkeypatch.setattr(tools.views, "pool", lambda row: {"provider": row})
    got = asyncio.run(tools.status(Workspace(tmp_path)))
    assert got == {"pools": [{"provider": "a"}, {"provider": "b"}]}


def test_route_ranks_and_excludes_the_authors_vendor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    excluded: list[set[str]] = []

    class Router:
        def decide(self, role: str, tier: Any, *, exclude_vendors: set[str]) -> RouteDecision:
            excluded.append(exclude_vendors)
            return RouteDecision(
                role_name=role,
                tier=tier or "standard",
                strategy="balanced",
                explicit=False,
                ranked=(
                    Ranked(RoleSpec("codex"), "codex", "normal", 2.5, ("plenty \x1b[2Jleft",)),
                ),
                excluded=((RoleSpec("claude-code"), "same vendor"),),
            )

    async def make_router(*_args: Any) -> Router:
        return Router()

    monkeypatch.setattr(service, "build_providers", lambda _settings: {})
    monkeypatch.setattr(autoroute, "make_router", make_router)
    got = asyncio.run(
        tools.route(Workspace(tmp_path), role="critic", tier="deep", author="claude-code")
    )
    assert excluded == [{"anthropic"}]
    assert got["role"] == "critic"
    assert got["tier"] == "deep"
    assert got["chosen"] == "codex"
    assert got["ranked"][0]["reasons"] == ["plenty left"]  # escapes removed
    assert got["excluded"] == [{"role": "claude-code", "reason": "same vendor"}]


def test_cli_mcp_without_the_extra(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import orchestra.mcp

    monkeypatch.delitem(sys.modules, "orchestra.mcp.server", raising=False)
    monkeypatch.delattr(orchestra.mcp, "server", raising=False)
    for name in [*(key for key in sys.modules if key.split(".")[0] == "mcp"), "mcp"]:
        monkeypatch.setitem(sys.modules, name, None)  # as if the SDK were not installed
    assert cli.main(["mcp"]) == 2
    assert 'pip install "ai-orchestra[mcp]"' in capsys.readouterr().err


def test_unguarded_restores_the_raw_streams() -> None:
    with terminal.guarded():
        guarded_out = sys.stdout
        with terminal.unguarded():
            assert not isinstance(sys.stdout, terminal.SafeStream)
            assert not isinstance(sys.stderr, terminal.SafeStream)
        assert sys.stdout is guarded_out


# ------------------------------------------------------ nesting without the variable


def test_ancestors_walk_up_from_this_process(tmp_path: Path) -> None:
    script = "import json; from orchestra.core import owner; print(json.dumps(owner.ancestors()))"
    out = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True, timeout=60
    ).stdout
    chain = [tuple(item) for item in json.loads(out)]
    # the test process started the child (the venv's python.exe may sit in between)
    assert owner.me() in chain[:2]


def test_ancestors_stop_at_a_reused_pid(monkeypatch: pytest.MonkeyPatch) -> None:
    parents = {10: 20, 20: 30, 30: 40, 40: 10}
    starts = {10: "500", 20: "400", 30: "600", 40: "100"}
    monkeypatch.setattr(owner, "me", lambda: (10, "500"))
    monkeypatch.setattr(owner, "_parents", lambda: parents.get)
    monkeypatch.setattr(owner, "started", starts.get)
    assert owner.ancestors() == [(20, "400")]  # 30 started after its "child" 20
    starts[30] = "300"
    assert owner.ancestors() == [(20, "400"), (30, "300"), (40, "100")]  # 10 seen: stop
    assert owner.ancestors(limit=1) == [(20, "400")]
    monkeypatch.setattr(owner, "me", lambda: (10, None))
    assert owner.ancestors() == []


def test_a_running_ancestor_refuses_agents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    space = Workspace(tmp_path)
    settings = space.settings(space.project(None), None)
    with service.open_store(settings) as store:
        run_id = store.start_run("run")  # owned by this process
    monkeypatch.setattr(owner, "ancestors", lambda: [owner.me()])
    for call in (
        tools.ask(space, "q"),
        tools.council(space, "q"),
        tools.review(space),
    ):
        with pytest.raises(OrchestraError, match=f"run #{run_id} launched"):
            asyncio.run(call)
    with service.open_store(settings) as store:
        store.finish_run(run_id, "done")
    monkeypatch.setattr(tools.queries, "review", _no_review)
    monkeypatch.setattr(tools.views, "review", lambda _outcome: {"ok": False})
    with pytest.raises(OrchestraError, match="no critic"):
        asyncio.run(tools.review(space))  # the guard lets it through now


async def _no_review(*_args: Any, **_kwargs: Any) -> str:
    return "outcome"


def test_a_child_of_a_running_owner_is_refused(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "s.sqlite3")
    run_id = store.start_run("run")
    script = (
        "import sys; from orchestra.core.state import StateStore;"
        "from orchestra.application.runs import refuse_inside_run;"
        "from pathlib import Path;refuse_inside_run(StateStore(Path(sys.argv[1])), 'ask')"
    )
    child = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "s.sqlite3")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert child.returncode != 0
    assert f"run #{run_id} launched" in child.stderr
    store.finish_run(run_id, "done")
    store.close()
    child = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "s.sqlite3")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert child.returncode == 0, child.stderr


# ---------------------------------------------------- async start -> result & read-only


def test_council_start_and_poll_with_fakes(tmp_path: Path) -> None:
    _write_fake_config(tmp_path / "config")
    space = Workspace(tmp_path, cancel_poll_s=0.05)

    async def run() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        started = await tools.council_start(space, "Which approach?", size=2)
        final = await _poll_done(space, started["run_id"])
        logs = await tools.run_log(space, started["run_id"])
        hist = await tools.history(space, limit=10)
        return started, final, logs, hist

    started, final, logs, hist = asyncio.run(run())
    assert started["mode"] == "council"
    assert started["status"] == "running"
    assert started["done"] is False
    assert final["status"] == "done"
    assert final["done"] is True
    assert final["error"] is None
    assert final["result"]["ok"] is True
    assert len(final["result"]["members"]) == 2
    assert final["result"]["synthesis"] is not None
    assert logs["complete"] is True
    assert logs["events"]
    assert any(row["id"] == started["run_id"] for row in hist["runs"])


def test_review_start_and_poll_with_fakes(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    _write_fake_config(
        tmp_path / "config",
        {"codex": "findings", "claude_code": "findings", "antigravity": "findings"},
    )
    space = Workspace(repo, cancel_poll_s=0.05)

    # Empty diff fails synchronously without creating a run.
    with pytest.raises(OrchestraError, match="nothing to review"):
        asyncio.run(tools.review_start(space))

    # A secret in the diff fails synchronously without creating a run.
    secret_file = repo / "secret.py"
    secret_file.write_text("KEY = 'AKIA" + "Q7RT2MXNB4WZ5KVJ'\n", encoding="utf-8")
    with pytest.raises(OrchestraError, match="not reviewed, nothing was sent"):
        asyncio.run(tools.review_start(space))
    secret_file.unlink()

    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")

    async def run() -> tuple[dict[str, Any], dict[str, Any]]:
        started = await tools.review_start(space)
        final = await _poll_done(space, started["run_id"])
        return started, final

    started, final = asyncio.run(run())
    assert started["mode"] == "review"
    assert started["target"] == "HEAD"
    assert started["status"] == "running"
    assert final["status"] == "done"
    assert final["done"] is True
    assert final["error"] is None
    assert final["result"]["ok"] is True
    assert final["result"]["findings"]


def test_council_start_reports_failed_when_all_agents_fail(tmp_path: Path) -> None:
    _write_fake_config(
        tmp_path / "config",
        {"claude_code": "quota", "codex": "quota", "antigravity": "quota"},
    )
    space = Workspace(tmp_path, cancel_poll_s=0.05)

    async def run() -> dict[str, Any]:
        started = await tools.council_start(space, "q", size=2)
        return await _poll_done(space, started["run_id"])

    final = asyncio.run(run())
    assert final["status"] == "failed"
    assert final["done"] is True
    assert final["error"]


def test_council_start_can_be_cancelled(tmp_path: Path) -> None:
    _write_fake_config(
        tmp_path / "config",
        {"claude_code": "hang", "antigravity": "hang"},
        disabled=("codex",),
    )
    space = Workspace(tmp_path, cancel_poll_s=0.05)

    async def run() -> dict[str, Any]:
        started = await tools.council_start(space, "q", size=2)
        settings = space.settings(space.project(None), None)
        with service.open_store(settings) as store:
            assert monitoring.request_cancel(store, started["run_id"]) == "running"
        return await _poll_done(space, started["run_id"], timeout_s=15.0)

    final = asyncio.run(run())
    assert final["status"] == "cancelled"
    assert final["done"] is True


def test_workspace_close_cancels_running_background_jobs(tmp_path: Path) -> None:
    _write_fake_config(
        tmp_path / "config",
        {"claude_code": "hang", "antigravity": "hang"},
        disabled=("codex",),
    )
    space = Workspace(tmp_path, cancel_poll_s=0.5)

    async def run() -> int:
        started = await tools.council_start(space, "q", size=2)
        await asyncio.sleep(0.05)
        await space.close()
        return int(started["run_id"])

    run_id = asyncio.run(run())
    settings = space.settings(space.project(None), None)
    with service.open_store(settings) as store:
        assert store.run_status(run_id) == "cancelled"


def test_dead_owner_run_is_reaped_by_run_result_and_history(tmp_path: Path) -> None:
    space = Workspace(tmp_path)
    settings = space.settings(space.project(None), None)
    db_path = settings.resolved_state_dir() / service.STATE_FILE_NAME
    script = (
        "import sys; from pathlib import Path;"
        "from orchestra.core.state import StateStore;"
        "s = StateStore(Path(sys.argv[1])); run = s.start_run('council');"
        "s.set_meta(run, 'cwd', sys.argv[2]); print(run); s.close()"
    )
    first = int(
        subprocess.run(
            [sys.executable, "-c", script, str(db_path), str(tmp_path)],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout.strip()
    )
    second = int(
        subprocess.run(
            [sys.executable, "-c", script, str(db_path), str(tmp_path)],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout.strip()
    )
    got = asyncio.run(tools.run_result(space, first))
    assert got["status"] == "cancelled"
    assert got["done"] is True
    hist = asyncio.run(tools.history(space, limit=10))
    by_id = {row["id"]: row for row in hist["runs"]}
    assert by_id[first]["status"] == "cancelled"
    assert by_id[second]["status"] == "cancelled"


def test_start_tools_enforce_both_recursion_guards_and_readers_stay_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    _write_fake_config(tmp_path / "config")
    space = Workspace(repo)
    settings = space.settings(space.project(None), None)

    # Guard 1: ORCHESTRA_DEPTH > 0
    monkeypatch.setenv(DEPTH_VAR, "1")
    for call in (
        tools.council_start(space, "q"),
        tools.review_start(space),
    ):
        with pytest.raises(OrchestraError, match="nested runs are refused"):
            asyncio.run(call)
    # Read-only tools still succeed while nested.
    assert asyncio.run(tools.history(space)) == {"runs": []}
    assert asyncio.run(tools.estimate(space, mode="fix"))["title"] == "run --mode fix"
    with service.open_store(settings) as store:
        assert store.list_runs(limit=10) == []

    # Guard 2: running ancestor without ORCHESTRA_DEPTH
    monkeypatch.delenv(DEPTH_VAR, raising=False)
    with service.open_store(settings) as store:
        active = store.start_run("run")
    monkeypatch.setattr(owner, "ancestors", lambda: [owner.me()])
    for call in (
        tools.council_start(space, "q"),
        tools.review_start(space),
    ):
        with pytest.raises(OrchestraError, match=f"run #{active} launched"):
            asyncio.run(call)
    with service.open_store(settings) as store:
        assert [r.id for r in store.list_runs(limit=10)] == [active]
        store.finish_run(active, "done")


def test_read_only_tools_validate_bounds_and_missing_runs(tmp_path: Path) -> None:
    space = Workspace(tmp_path)
    with pytest.raises(OrchestraError, match="limit must be between"):
        asyncio.run(tools.history(space, limit=0))
    with pytest.raises(OrchestraError, match="limit must be between"):
        asyncio.run(tools.history(space, limit=tools.MAX_HISTORY + 1))
    with pytest.raises(OrchestraError, match="after must be"):
        asyncio.run(tools.run_log(space, 1, after=-1))
    with pytest.raises(OrchestraError, match="no run with id"):
        asyncio.run(tools.run_log(space, 999))
    with pytest.raises(OrchestraError, match="no run with id"):
        asyncio.run(tools.run_result(space, 999))
    with pytest.raises(OrchestraError, match="no run with id"):
        asyncio.run(tools.run_diff(space, 999))


def test_read_only_tools_history_log_diff_and_estimate(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    _write_fake_config(tmp_path / "config")
    space = Workspace(repo)
    settings = space.settings(space.project(None), None)
    base = _git(repo, "rev-parse", "HEAD")
    with service.open_store(settings) as store:
        no_branch = store.start_run("ask")
        store.set_meta(no_branch, "cwd", str(repo))
        store.finish_run(no_branch, "done")
        run_id = store.start_run("run:fix")
        branch = f"orchestra/{run_id}-fix"
        _git(repo, "switch", "-q", "-c", branch)
        (repo / "app.py").write_text("x = 2  # \x1b[31mred\x1b[0m\n", encoding="utf-8")
        _git(repo, "commit", "-q", "-am", "agent work")
        sha = _git(repo, "rev-parse", "--short", "HEAD")
        _git(repo, "switch", "-q", "main")
        for key, value in {
            "repo": str(repo),
            "branch": branch,
            "base": base,
            "commit": sha,
            "proof": "tests",
            "task": "fix x",
        }.items():
            store.set_meta(run_id, key, value)
        store.add_event(run_id, "step \x1b[2Jone")
        store.add_event(run_id, "step two")
        store.finish_run(run_id, "done")

    with pytest.raises(OrchestraError, match="has no branch"):
        asyncio.run(tools.run_diff(space, no_branch))

    diff = asyncio.run(tools.run_diff(space, run_id))
    assert diff["branch"] == branch
    assert "+x = 2" in diff["diff"]
    assert "\x1b" not in diff["diff"]
    assert diff["truncated"] is False

    page1 = asyncio.run(tools.run_log(space, run_id, limit=1))
    assert [e["line"] for e in page1["events"]] == ["step one"]
    assert page1["more"] is True and page1["complete"] is False
    page2 = asyncio.run(tools.run_log(space, run_id, after=page1["cursor"], limit=10))
    assert [e["line"] for e in page2["events"]] == ["step two"]
    assert page2["more"] is False and page2["complete"] is True

    hist = asyncio.run(tools.history(space, limit=5, mode="run:fix"))
    assert [row["id"] for row in hist["runs"]] == [run_id]

    est = asyncio.run(tools.estimate(space, mode="fix"))
    assert est["title"] == "run --mode fix"
    assert isinstance(est["calls"], list)
    assert isinstance(est["pools"], list)
    assert isinstance(est["notes"], list)
    with pytest.raises(OrchestraError, match="unknown mode"):
        asyncio.run(tools.estimate(space, mode="no-such-mode"))


def test_a_project_does_not_read_the_runs_of_another(tmp_path: Path) -> None:
    mine, other = tmp_path / "mine", tmp_path / "other"
    for folder in (mine, other):
        (folder / "sub").mkdir(parents=True)
    space = Workspace(mine)
    with service.open_store(space.settings(space.project(None), None)) as store:
        runs = {}
        for name, where in (("mine", mine), ("sub", mine / "sub"), ("other", other)):
            runs[name] = store.start_run("council")
            store.set_meta(runs[name], "cwd", str(where))
            store.finish_run(runs[name], "done")
        runs["unknown"] = store.start_run("ask")
    shown = asyncio.run(tools.history(space, limit=10))["runs"]
    assert {run["id"] for run in shown} == {runs["mine"], runs["sub"]}
    for name in ("other", "unknown"):
        for read in (tools.run_result, tools.run_log, tools.run_diff):
            for cwd in (None, str(other)):  # naming the folder is no key to it
                with pytest.raises(OrchestraError, match="no run with id"):
                    asyncio.run(read(space, runs[name], cwd=cwd))


def test_a_result_that_cannot_be_saved_ends_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from orchestra.core.state import StateStore

    space = Workspace(tmp_path)
    settings = space.settings(space.project(None), None)
    with service.open_store(settings) as store:
        run_id = store.start_run("council")
    save = StateStore.set_meta

    def locked(self: StateStore, run: int, key: str, value: str) -> None:
        if key == tools.RESULT_META_KEY:
            raise sqlite3.OperationalError("database is locked")
        save(self, run, key, value)

    monkeypatch.setattr(StateStore, "set_meta", locked)

    async def work(_store: StateStore) -> int:
        return 42

    asyncio.run(
        tools._run_background(
            space,
            settings,
            run_id,
            mode="council",
            work=work,
            format_result=lambda found: ({"answer": found}, None),
        )
    )
    with service.open_store(settings) as store:
        assert store.run_status(run_id) == "failed"
        assert "locked" in store.meta(run_id)[tools.ERROR_META_KEY]
