"""Live progress: safe text, per-CLI event shapes (captured live 2026-12-16), reporter."""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra.core import progress
from orchestra.core.config import ClaudeCodeSettings, ProviderSettings
from orchestra.providers import Antigravity, ClaudeCode, Codex, Copilot, OpenCode, TaskRequest

CWD = Path("C:/work/probe") if sys.platform == "win32" else Path("/work/probe")
FAKE = Path(__file__).resolve().parent.parent / "helpers" / "fake_cli.py"


# ------------------------------------------------------------------ text safety
@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("\x1b[31mred\x1b[0m text", "red text"),
        ("\x1b]0;evil title\x07ls", "ls"),  # OSC: would retitle the terminal
        ("a\rb\x08c\x00d", "a b c d"),
        ("safe\u202eexe.txt", "safe exe.txt"),  # bidi override reorders what you read
        ("  many \n\t spaces  ", "many spaces"),
        ("\x9b2Jclear", "2Jclear"),  # C1 CSI
    ],
)
def test_clean_strips_escapes_and_controls(raw: str, shown: str) -> None:
    assert progress.clean(raw) == shown


def test_clean_truncates_to_one_short_line() -> None:
    text = progress.clean("x" * 500, width=20)
    assert len(text) == 20 and text.endswith("…")


def test_short_path_and_shell_unwrap() -> None:
    assert progress.short_path(str(CWD / "src" / "app.py"), CWD) == str(Path("src/app.py"))
    assert progress.short_path(str(CWD), CWD) == "."
    assert progress.short_path("relative.py", CWD) == "relative.py"
    elsewhere = str(Path(CWD.anchor) / "other" / "x.py")
    assert progress.short_path(elsewhere, CWD) == elsewhere
    codex_cmd = (
        '"C:\\WINDOWS\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" -Command '
        "'Get-ChildItem -File; Get-Content -Raw notes.txt'"
    )
    assert progress.unwrap_shell(codex_cmd) == "Get-ChildItem -File; Get-Content -Raw notes.txt"
    assert progress.unwrap_shell("/bin/bash -lc 'pytest -q'") == "pytest -q"
    assert progress.unwrap_shell("ssh -c aes host") == "ssh -c aes host"  # not a shell


def test_describe_tool_picks_the_telling_argument() -> None:
    assert progress.describe_tool("Grep", {"pattern": "TODO", "path": "x"}) == "Grep x"
    assert progress.describe_tool("run_command", {"CommandLine": "dir"}) == "run_command dir"
    assert progress.describe_tool("Glob", "not a mapping") == "Glob"
    assert progress.describe_tool(None, {"command": "ls"}) is None
    assert progress.describe_tool("  ", {}) is None


# ------------------------------------------------------------ event shapes
def _providers() -> dict[str, Any]:
    plain = ProviderSettings()
    return {
        "claude": ClaudeCode(ClaudeCodeSettings()),
        "codex": Codex(plain),
        "agy": Antigravity(plain),
        "copilot": Copilot(plain),
        "opencode": OpenCode(plain),
    }


NOTES = str(CWD / "notes.txt")
CASES: list[tuple[str, dict[str, Any], str | None]] = [
    (
        "claude",
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Glob", "input": {"pattern": "*"}},
            {"type": "tool_use", "name": "Read", "input": {"file_path": NOTES}},
        ]}},
        "Glob *; Read notes.txt",
    ),
    ("claude", {"type": "assistant", "message": {"content": [{"type": "text"}]}}, None),
    (
        "claude",
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "StructuredOutput", "input": {"answer": "x"}},
        ]}},
        None,
    ),
    (
        "codex",
        {"type": "item.started", "item": {"type": "command_execution",
         "command": "Get-Content -LiteralPath .\\\\notes.txt"}},
        "run Get-Content -LiteralPath .\\notes.txt",
    ),
    ("claude", {"type": "assistant", "message": "garbage"}, None),
    ("claude", {"type": "system", "subtype": "init"}, None),
    (
        "codex",
        {"type": "item.started", "item": {"type": "command_execution",
         "command": "\"C:\\\\pwsh.exe\" -Command 'pytest -q'", "status": "in_progress"}},
        "run pytest -q",
    ),
    ("codex", {"type": "item.started", "item": {"type": "tool_call", "tool": "exec"}}, None),
    (
        "codex",
        {"type": "item.completed", "item": {"type": "file_change",
         "changes": [{"path": str(CWD / "a.py"), "kind": "update"}, {"path": "b.py"}, "x"]}},
        "edit a.py, b.py",
    ),
    ("codex", {"type": "item.completed", "item": {"type": "file_change", "changes": []}}, None),
    (
        "codex",
        {"type": "item.started", "item": {"type": "mcp_tool_call", "server": "docs",
         "tool": "search", "arguments": {"query": "asyncio"}}},
        "docs.search asyncio",
    ),
    ("codex", {"type": "item.started", "item": {"type": "web_search", "query": "x"}}, "search x"),
    ("codex", {"type": "item.completed", "item": {"type": "command_execution"}}, None),
    ("codex", {"type": "turn.completed"}, None),
    (
        "agy",
        {"event": "step_update", "step_update": {"state": "ACTIVE", "step_type": "tool",
         "tool_name": "read_file", "tool_info": {"name": "read_file",
         "parameters": {"Path": NOTES}}}},
        "read_file notes.txt",
    ),
    (
        "agy",
        {"event": "step_update", "step_update": {"state": "ERROR", "step_type": "tool",
         "tool_name": "run_command",
         "tool_info": {"parameters": {"CommandLine": "Get-ChildItem -Name"}}}},
        "run_command Get-ChildItem -Name (failed)",
    ),
    (
        "agy",
        {"event": "step_update", "step_update": {"state": "DONE", "step_type": "tool",
         "tool_info": {"name": "read_file"}}},
        None,
    ),
    ("agy", {"event": "step_update", "step_update": {"step_type": "agent_response"}}, None),
    ("agy", {"event": "init"}, None),
    (
        "copilot",
        {"type": "tool.execution_start", "data": {"toolName": "powershell",
         "arguments": {"command": "Set-Content marker.txt OK", "description": "x"}}},
        "powershell Set-Content marker.txt OK",
    ),
    ("copilot", {"type": "assistant.message", "data": {}}, None),
    (
        "opencode",
        {"type": "tool_use", "part": {"type": "tool", "tool": "read",
         "state": {"status": "completed", "input": {"filePath": NOTES}}}},
        "read notes.txt",
    ),
    ("opencode", {"type": "text", "part": {}}, None),
]  # fmt: skip


@pytest.mark.parametrize(("who", "event", "expected"), CASES)
def test_progress_text_per_cli(who: str, event: dict[str, Any], expected: str | None) -> None:
    assert _providers()[who].progress_text(event, CWD) == expected


# -------------------------------------------------------------- reporter
def test_stderr_reporter_cleans_and_drops_repeats() -> None:
    out = io.StringIO()
    report = progress.StderrReporter(out, width=30)
    report("codex", "run pytest")
    report("codex", "run pytest")  # repeat of the same agent: dropped
    report("claude-code", "run pytest")  # another agent: shown
    report("codex", "\x1b[2J")  # nothing left after cleaning: dropped
    report("codex", "y" * 100)
    lines = out.getvalue().splitlines()
    assert len(lines) == 3
    assert lines[0].split()[1:] == ["codex", "run", "pytest"]
    assert lines[0].split()[0].endswith("s")
    assert "claude-code" in lines[1]
    assert lines[2].endswith("…") and "\x1b" not in out.getvalue()


def test_reporting_is_scoped() -> None:
    seen: list[tuple[str, str]] = []
    assert progress.current() is None
    with progress.reporting(lambda who, text: seen.append((who, text))):
        report = progress.current()
        assert report is not None
        report("a", "b")
    assert progress.current() is None
    assert seen == [("a", "b")]


def test_provider_run_reports_steps_through_the_real_transport(tmp_path: Path) -> None:
    provider = ClaudeCode(
        ClaudeCodeSettings(executable=(sys.executable, str(FAKE), "claude", "ok"), timeout_s=60)
    )
    seen: list[tuple[str, str]] = []
    request = TaskRequest(prompt="hi", cwd=tmp_path.resolve(), model="sonnet")
    with progress.reporting(lambda who, text: seen.append((who, text))):
        result = asyncio.run(provider.run(request))
    assert result.ok
    assert seen[0] == ("claude-code", "started (sonnet)")
    assert ("claude-code", "Read app.py") in seen
    assert seen[-1][1].startswith("done in ")


def test_provider_run_is_silent_without_a_reporter(tmp_path: Path) -> None:
    provider = ClaudeCode(
        ClaudeCodeSettings(executable=(sys.executable, str(FAKE), "claude", "quota"), timeout_s=60)
    )
    seen: list[tuple[str, str]] = []
    request = TaskRequest(prompt="hi", cwd=tmp_path)
    result = asyncio.run(provider.run(request))
    assert not result.ok and seen == []
    with progress.reporting(lambda who, text: seen.append((who, text))):
        result = asyncio.run(provider.run(request))
    assert seen[-1][1].startswith("failed (quota) in ")
