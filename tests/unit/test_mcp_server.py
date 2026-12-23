"""``orchestra mcp``: the server on the official SDK (in memory, no subprocess)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra import cli, service
from orchestra.core import progress, terminal
from orchestra.core.env import DEPTH_VAR
from orchestra.mcp import tools
from orchestra.mcp.tools import Workspace

pytest.importorskip("mcp")

FAKE = Path(__file__).resolve().parent.parent / "helpers" / "fake_cli.py"
_BINARIES = {"claude_code": "claude", "codex": "codex", "antigravity": "agy"}


def _write_fake_config(
    config_dir: Path,
    scenarios: dict[str, str] | None = None,
    *,
    disabled: tuple[str, ...] = (),
) -> None:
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


def test_server_lists_read_only_tools(tmp_path: Path) -> None:
    from mcp import Client

    from orchestra.mcp import server

    async def run() -> Any:
        async with Client(server.build(Workspace(tmp_path))) as client:
            return (await client.list_tools()).tools

    listed = {tool.name: tool for tool in asyncio.run(run())}
    assert set(listed) == {
        "ask",
        "council",
        "council_start",
        "review",
        "review_start",
        "run_result",
        "status",
        "route",
        "history",
        "run_log",
        "run_diff",
        "estimate",
    }
    for tool in listed.values():
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
    assert listed["ask"].input_schema["required"] == ["prompt"]
    assert listed["council"].input_schema["properties"]["size"]["maximum"] == tools.MAX_COUNCIL
    assert (
        listed["council_start"].input_schema["properties"]["size"]["maximum"] == tools.MAX_COUNCIL
    )
    assert listed["history"].input_schema["properties"]["limit"]["maximum"] == tools.MAX_HISTORY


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
        ("council_start", {"question": "q"}),
        ("review", {}),
        ("review_start", {}),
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


def test_server_closes_running_jobs_when_client_disconnects(tmp_path: Path) -> None:
    from mcp import Client

    from orchestra.mcp import server

    _write_fake_config(
        tmp_path / "config",
        {"claude_code": "hang", "antigravity": "hang"},
        disabled=("codex",),
    )
    space = Workspace(tmp_path, cancel_poll_s=0.5)

    async def run() -> int:
        async with Client(server.build(space)) as client:
            started = await client.call_tool("council_start", {"question": "q", "size": 2})
            assert not started.is_error
            payload = started.structured_content
            assert payload["status"] == "running"
            run_id = int(payload["run_id"])
            await asyncio.sleep(0.05)
        return run_id

    run_id = asyncio.run(run())
    settings = space.settings(space.project(None), None)
    with service.open_store(settings) as store:
        assert store.run_status(run_id) == "cancelled"


def test_server_council_start_poll_and_read_only_tools(tmp_path: Path) -> None:
    from mcp import Client

    from orchestra.mcp import server

    _write_fake_config(tmp_path / "config")
    space = Workspace(tmp_path, cancel_poll_s=0.05)

    async def run() -> dict[str, Any]:
        async with Client(server.build(space)) as client:
            started = await client.call_tool("council_start", {"question": "q?", "size": 2})
            assert not started.is_error
            run_id = int(started.structured_content["run_id"])
            final: dict[str, Any] = {}
            for _ in range(400):
                polled = await client.call_tool("run_result", {"run_id": run_id})
                assert not polled.is_error
                final = polled.structured_content
                if final["done"]:
                    break
                await asyncio.sleep(0.05)
            hist = await client.call_tool("history", {"limit": 5})
            logs = await client.call_tool("run_log", {"run_id": run_id})
            est = await client.call_tool("estimate", {"mode": "fix"})
            assert not hist.is_error and not logs.is_error and not est.is_error
            return {
                "run_id": run_id,
                "final": final,
                "history": hist.structured_content,
                "logs": logs.structured_content,
                "estimate": est.structured_content,
            }

    out = asyncio.run(run())
    assert out["final"]["status"] == "done"
    assert out["final"]["result"]["ok"] is True
    assert any(row["id"] == out["run_id"] for row in out["history"]["runs"])
    assert out["logs"]["complete"] is True
    assert out["estimate"]["title"] == "run --mode fix"
