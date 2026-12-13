from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from orchestra import __version__
from orchestra.cli import main
from orchestra.core.env import build_child_env
from orchestra.core.process import ProcessSpec, run_process_sync


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main(["--version"])
    assert info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: orchestra" in capsys.readouterr().out


def test_paths_json(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["paths", "--json"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["state_dir"] == str(tmp_path / "state")
    assert info["config_files"][0].endswith("config.toml")


def test_paths_human(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["paths"]) == 0
    assert "state dir" in capsys.readouterr().out


def test_config_error_exits_2(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".orchestra.toml").write_text("bogus = 1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main(["paths"]) == 2
    assert "invalid configuration" in capsys.readouterr().err


def test_output_is_utf8_through_a_pipe(tmp_path: Path) -> None:
    """Cyrillic paths must survive Windows pipes (default ANSI code page)."""
    state = tmp_path / "состояние"
    env = build_child_env(extra={"ORCHESTRA_STATE_DIR": str(state)})
    env.pop("PYTHONUTF8", None)
    env.pop("PYTHONIOENCODING", None)
    result = run_process_sync(
        ProcessSpec(argv=(sys.executable, "-m", "orchestra", "paths", "--json"), env=env)
    )
    assert result.ok, result.stderr_text
    assert json.loads(result.stdout_text)["state_dir"] == str(state)
