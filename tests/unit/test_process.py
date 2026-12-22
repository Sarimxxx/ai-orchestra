from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from orchestra.core import process
from orchestra.core.errors import UnsafeExecutableError
from orchestra.core.process import (
    ProcessResult,
    ProcessSpec,
    run_process_sync,
    validate_argv,
)
from tests.support import IS_WINDOWS, pid_alive, wait_until_dead

Argv = Callable[..., tuple[str, ...]]


def run(
    argv: tuple[str, ...],
    env: dict[str, str],
    *,
    stdin: bytes | None = None,
    timeout_s: float = 60.0,
    idle_timeout_s: float | None = None,
    max_output_bytes: int = 32 * 1024 * 1024,
) -> ProcessResult:
    spec = ProcessSpec(
        argv=argv,
        env=env,
        stdin=stdin,
        timeout_s=timeout_s,
        idle_timeout_s=idle_timeout_s,
        max_output_bytes=max_output_bytes,
    )
    return run_process_sync(spec)


def test_stdin_round_trip_keeps_utf8_bytes(child_argv: Argv, child_env: dict[str, str]) -> None:
    payload = "Привет, мир — 你好 — 🎻\n".encode() * 200
    result = run(child_argv("echo", "0"), child_env, stdin=payload)
    assert result.ok
    assert result.stdout == payload
    assert result.stderr_text == f"err:{len(payload)}"
    assert result.stdout_text.startswith("Привет")


def test_prompt_longer_than_any_command_line(child_argv: Argv, child_env: dict[str, str]) -> None:
    payload = b"a" * 200_000  # far beyond cmd.exe (8191) and CreateProcess (32767) limits
    result = run(child_argv("echo", "0"), child_env, stdin=payload)
    assert result.ok
    assert len(result.stdout) == len(payload)


def test_exit_code_is_reported(child_argv: Argv, child_env: dict[str, str]) -> None:
    result = run(child_argv("echo", "3"), child_env, stdin=b"")
    assert result.returncode == 3
    assert not result.ok
    assert not result.killed


def test_no_stdin_means_immediate_eof(child_argv: Argv, child_env: dict[str, str]) -> None:
    result = run(child_argv("stdin-len"), child_env, stdin=None, timeout_s=20)
    assert result.ok
    assert result.stdout_text.strip() == "0"


def test_large_output_on_both_pipes_does_not_deadlock(
    child_argv: Argv, child_env: dict[str, str]
) -> None:
    result = run(child_argv("big", "4"), child_env)
    assert result.ok
    assert len(result.stdout) == 4 * 1024 * 1024
    assert len(result.stderr) == 4 * 1024 * 1024
    assert not result.truncated


def test_output_is_bounded(child_argv: Argv, child_env: dict[str, str]) -> None:
    result = run(child_argv("big", "2"), child_env, max_output_bytes=100_000)
    assert result.ok
    assert len(result.stdout) == 100_000
    assert result.truncated


def test_timeout_kills_the_whole_tree(child_argv: Argv, child_env: dict[str, str]) -> None:
    result = run(child_argv("spawn-sleep", "60"), child_env, timeout_s=3)
    assert result.timed_out
    assert not result.ok
    grandchild = int(result.stdout_text.split()[0])
    assert wait_until_dead(grandchild), "grandchild survived the timeout"


def test_leftover_grandchildren_die_after_normal_exit(
    child_env: dict[str, str], tmp_path: Path
) -> None:
    script = tmp_path / "orphan.py"
    script.write_text(
        "import subprocess, sys\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(p.pid, flush=True)\n",
        encoding="utf-8",
    )
    result = run((sys.executable, str(script)), child_env, timeout_s=30)
    assert result.ok, result.stderr_text
    orphan = int(result.stdout_text.split()[0])
    assert wait_until_dead(orphan), "orphaned grandchild outlived its supervisor"


def test_a_finished_child_is_noticed_without_waiting_for_a_poll(
    child_argv: Argv, child_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its exit wakes the supervisor. The poll is only for a child whose descendant keeps
    the pipes open (above); it used to add about 60 ms to every process we start."""
    monkeypatch.setattr(process, "_EXIT_POLL_S", 60.0)
    result = run(child_argv("echo", "3"), child_env, stdin=b"")
    assert result.returncode == 3
    assert result.duration_s < 30


def test_idle_timeout_fires_on_silence(child_argv: Argv, child_env: dict[str, str]) -> None:
    result = run(child_argv("sleep", "60"), child_env, idle_timeout_s=1.5)
    assert result.idle_timed_out
    assert not result.timed_out
    assert result.duration_s < 30


def test_idle_timeout_does_not_fire_while_output_flows(
    child_argv: Argv, child_env: dict[str, str]
) -> None:
    result = run(child_argv("chatty", "3"), child_env, idle_timeout_s=1.5)
    assert result.ok
    assert result.stdout_text.count("tick") >= 10


def test_child_sees_only_the_env_we_pass(child_argv: Argv) -> None:
    env = {"MARKER": "1"}
    if IS_WINDOWS:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    result = run(child_argv("env"), env, timeout_s=30)
    assert result.ok, result.stderr_text
    seen = json.loads(result.stdout_text)
    assert seen.get("MARKER") == "1"
    assert not any(name.upper().endswith("_API_KEY") for name in seen)


class TestValidateArgv:
    def test_rejects_empty(self) -> None:
        with pytest.raises(UnsafeExecutableError, match="empty"):
            validate_argv(())

    def test_rejects_relative_path(self) -> None:
        with pytest.raises(UnsafeExecutableError, match="absolute"):
            validate_argv(("python",))

    def test_rejects_missing_file(self, tmp_path: Path) -> None:
        missing = tmp_path / ("nope.exe" if IS_WINDOWS else "nope")
        with pytest.raises(UnsafeExecutableError, match="does not exist"):
            validate_argv((str(missing),))

    @pytest.mark.parametrize("suffix", [".cmd", ".bat", ".ps1", ""])
    def test_rejects_non_exe_on_windows(self, tmp_path: Path, suffix: str) -> None:
        shim = tmp_path / f"codex{suffix}"
        shim.write_text("@echo off\n", encoding="utf-8")
        with pytest.raises(UnsafeExecutableError, match=r"only native \.exe"):
            validate_argv((str(shim),), windows=True)

    def test_accepts_exe_on_windows(self, tmp_path: Path) -> None:
        exe = tmp_path / "tool.exe"
        exe.write_bytes(b"MZ")
        validate_argv((str(exe), "--flag"), windows=True)

    def test_rejects_nul_in_arguments(self) -> None:
        with pytest.raises(UnsafeExecutableError, match="NUL"):
            validate_argv((sys.executable, "a\x00b"))

    @pytest.mark.skipif(not IS_WINDOWS, reason=".cmd shims are a Windows hazard")
    def test_cmd_shim_is_never_started(self, tmp_path: Path) -> None:
        marker = tmp_path / "pwned.txt"
        shim = tmp_path / "evil.cmd"
        shim.write_text(f'echo pwned > "{marker}"\r\n', encoding="utf-8")
        with pytest.raises(UnsafeExecutableError):
            run_process_sync(ProcessSpec(argv=(str(shim),), env=dict(os.environ)))
        assert not marker.exists()


def test_pid_alive_reports_current_process() -> None:
    assert pid_alive(os.getpid())


def test_stdout_lines_reach_the_callback_while_running(
    child_argv: Argv, child_env: dict[str, str]
) -> None:
    lines: list[bytes] = []
    spec = ProcessSpec(
        argv=child_argv("echo", "0"),
        env=child_env,
        stdin="один\r\ntwo\n\nlast without newline".encode(),
        on_stdout_line=lines.append,
    )
    result = run_process_sync(spec)
    assert result.ok
    assert lines == ["один".encode(), b"two", b"", b"last without newline"]


def test_failing_callback_never_breaks_the_run(child_argv: Argv, child_env: dict[str, str]) -> None:
    calls: list[bytes] = []

    def explode(line: bytes) -> None:
        calls.append(line)
        raise RuntimeError("display bug")

    spec = ProcessSpec(
        argv=child_argv("echo", "0"), env=child_env, stdin=b"a\nb\nc\n", on_stdout_line=explode
    )
    result = run_process_sync(spec)
    assert result.ok
    assert result.stdout == b"a\nb\nc\n"
    assert calls == [b"a"]  # switched off after the first failure


def test_line_splitter_skips_lines_over_the_limit() -> None:
    from orchestra.core.process import _LineSplitter

    lines: list[bytes] = []
    splitter = _LineSplitter(lines.append, limit=5)
    for chunk in (b"ok\nthis-is-too", b"-long\nfine\r\n", b"also-too-long-tail"):
        splitter.feed(chunk)
    splitter.finish()
    assert lines == [b"ok", b"fine"]
