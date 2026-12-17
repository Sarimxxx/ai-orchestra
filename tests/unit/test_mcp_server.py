"""``orchestra mcp``: the server on the official SDK (in memory, no subprocess)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra import cli
from orchestra.core import progress, terminal
from orchestra.core.env import DEPTH_VAR
from orchestra.mcp import tools
from orchestra.mcp.tools import Workspace

pytest.importorskip("mcp")


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORCHESTRA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ORCHESTRA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv(DEPTH_VAR, raising=False)


def _call(space: Workspace, name: str, arguments: dict[str, Any]) -> Any:
    from mcp import Client

    from orchestra.mcp import server

    messages: list[str | None] = []

    async def on_progress(_value: float, _total: float | None, message: str | None) -> None:
        messages.append(message)

    async def run() -> Any:
        async with Client(server.build(space)) as client:
            return await client.call_tool(name, arguments, progress_callback=on_progress)

    return asyncio.run(run()), messages


def test_server_lists_five_read_only_tools(tmp_path: Path) -> None:
    from mcp import Client

    from orchestra.mcp import server

    async def run() -> Any:
        async with Client(server.build(Workspace(tmp_path))) as client:
            return (await client.list_tools()).tools

    listed = {tool.name: tool for tool in asyncio.run(run())}
    assert set(listed) == {"ask", "council", "review", "status", "route"}
    for tool in listed.values():
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
    assert listed["ask"].input_schema["required"] == ["prompt"]
    assert listed["council"].input_schema["properties"]["size"]["maximum"] == tools.MAX_COUNCIL


def test_server_reports_errors_and_refuses_nesting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    space = Workspace(tmp_path)
    result, _ = _call(space, "ask", {"prompt": "q", "cwd": "missing"})
    assert result.is_error
    assert "not a folder" in result.content[0].text

    monkeypatch.setenv(DEPTH_VAR, "1")
    for name, arguments in (
        ("ask", {"prompt": "q"}),
        ("council", {"question": "q"}),
        ("review", {}),
    ):
        result, _ = _call(space, name, arguments)
        assert result.is_error, name
        assert "nested runs are refused" in result.content[0].text


def test_server_sends_agent_steps_as_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def ask(_space: Workspace, prompt: str, **_kwargs: Any) -> dict[str, Any]:
        report = progress.current()
        assert report is not None
        report("codex", "Read app.py\x1b]0;owned\x07")
        report("codex", "run pytest")  # the result follows at once: no step may be lost
        return {"ok": True, "text": f"answer to {prompt}"}

    monkeypatch.setattr(tools, "ask", ask)
    result, messages = _call(Workspace(tmp_path), "ask", {"prompt": "q"})
    assert not result.is_error
    assert result.structured_content == {"ok": True, "text": "answer to q"}
    assert messages == ["codex: Read app.py", "codex: run pytest"]


def test_cli_mcp_serves_with_the_folder_and_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from orchestra.mcp import server

    seen: list[Any] = []

    def serve(root: Path, profile: str | None) -> None:
        seen.append((root, profile, sys.stdout))

    monkeypatch.setattr(server, "serve", serve)
    assert cli.main(["--profile", "cheap", "mcp", "--cwd", str(tmp_path)]) == 0
    root, profile, stdout = seen[0]
    assert (root, profile) == (tmp_path.resolve(), "cheap")
    assert not isinstance(stdout, terminal.SafeStream)  # the SDK needs the real stream
