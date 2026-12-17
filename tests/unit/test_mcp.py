"""``orchestra mcp``: the tools on the application layer and the server on the SDK."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra import autoroute, cli, service
from orchestra.core import owner, terminal
from orchestra.core.env import DEPTH_VAR
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.mcp import tools
from orchestra.mcp.tools import Workspace
from orchestra.roles import RoleSpec
from orchestra.routing.router import Ranked, RouteDecision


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
