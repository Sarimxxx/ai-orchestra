"""Install the plugin from this checkout into each real CLI (no quota is spent).

Claude Code and Codex get a throwaway config directory, so the user's own settings are
never touched. Antigravity has no such switch, so it is only validated, not installed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from orchestra.core.env import build_child_env
from orchestra.core.errors import OrchestraError
from orchestra.core.process import ProcessResult, ProcessSpec, run_process_sync
from orchestra.core.resolve import resolve_executable

pytestmark = pytest.mark.live
ROOT = Path(__file__).resolve().parents[2]
SKILLS = ("ask", "council", "doctor", "review", "run", "status")


def _cli(binary: str, *args: str, cwd: Path, env: dict[str, str] | None = None) -> ProcessResult:
    try:
        exe = resolve_executable(binary)
    except OrchestraError as exc:
        pytest.skip(str(exc))
    spec = ProcessSpec(argv=exe.argv(*args), env=build_child_env(extra=env), cwd=cwd, timeout_s=180)
    return run_process_sync(spec)


def test_claude_code_installs_from_the_checkout(tmp_path: Path) -> None:
    env = {"CLAUDE_CONFIG_DIR": str(tmp_path / "claude")}
    for args in (
        ("plugin", "validate", "--strict", str(ROOT / "plugin")),
        ("plugin", "marketplace", "add", str(ROOT)),
        ("plugin", "install", "orchestra@ai-orchestra"),
    ):
        result = _cli("claude", *args, cwd=tmp_path, env=env)
        assert result.ok, result.stderr_text or result.stdout_text
    details = _cli("claude", "plugin", "details", "orchestra@ai-orchestra", cwd=tmp_path, env=env)
    assert all(skill in details.stdout_text for skill in SKILLS)


def test_codex_installs_and_shows_the_skills(tmp_path: Path) -> None:
    env = {"CODEX_HOME": str(tmp_path / "codex")}
    (tmp_path / "codex").mkdir()
    for args in (
        ("plugin", "marketplace", "add", str(ROOT)),
        ("plugin", "add", "orchestra@ai-orchestra"),
    ):
        result = _cli("codex", *args, cwd=tmp_path, env=env)
        assert result.ok, result.stderr_text or result.stdout_text
    spec = ProcessSpec(
        argv=resolve_executable("codex").argv("debug", "prompt-input"),
        env=build_child_env(extra=env),
        cwd=tmp_path,
        stdin=b"hi",
        timeout_s=180,
    )
    prompt = run_process_sync(spec)
    assert prompt.ok, prompt.stderr_text
    assert all(f"orchestra:{skill}" in prompt.stdout_text for skill in SKILLS)


def test_antigravity_validates_the_plugin(tmp_path: Path) -> None:
    result = _cli("agy", "plugin", "validate", "--strict", str(ROOT / "plugin"), cwd=tmp_path)
    assert result.ok, result.stderr_text or result.stdout_text
    assert "skills 6" in result.stdout_text
