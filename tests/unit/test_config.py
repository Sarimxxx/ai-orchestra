from __future__ import annotations

from pathlib import Path

import pytest

from orchestra.core import paths
from orchestra.core.config import (
    PROJECT_FILE_NAME,
    USER_FILE_NAME,
    Settings,
    deep_merge,
    load_settings,
)
from orchestra.core.errors import ConfigError


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_defaults_without_files(tmp_path: Path) -> None:
    settings = load_settings(cwd=tmp_path, config_dir=tmp_path / "cfg")
    assert settings == Settings()
    assert settings.providers.codex.enabled
    assert settings.providers.claude_code.timeout_s == 900.0


def test_project_layer_overrides_user_layer_key_by_key(tmp_path: Path) -> None:
    user_dir, project = tmp_path / "cfg", tmp_path / "repo"
    write(
        user_dir / USER_FILE_NAME,
        "max_output_mb = 64\n[providers.codex]\ntimeout_s = 100\nidle_timeout_s = 50\n",
    )
    write(project / PROJECT_FILE_NAME, "[providers.codex]\ntimeout_s = 200\n")
    settings = load_settings(cwd=project, config_dir=user_dir)
    assert settings.max_output_mb == 64
    assert settings.providers.codex.timeout_s == 200
    assert settings.providers.codex.idle_timeout_s == 50


def test_unknown_keys_are_rejected_with_the_file_name(tmp_path: Path) -> None:
    write(tmp_path / PROJECT_FILE_NAME, "[providers.codex]\ntimeuot_s = 5\n")
    with pytest.raises(ConfigError, match=r"\.orchestra\.toml") as info:
        load_settings(cwd=tmp_path, config_dir=tmp_path / "none")
    assert "timeuot_s" in str(info.value)


def test_invalid_values_are_rejected(tmp_path: Path) -> None:
    write(tmp_path / PROJECT_FILE_NAME, "max_output_mb = 0\n")
    with pytest.raises(ConfigError, match="max_output_mb"):
        load_settings(cwd=tmp_path, config_dir=tmp_path / "none")


def test_broken_toml_is_a_config_error(tmp_path: Path) -> None:
    write(tmp_path / PROJECT_FILE_NAME, "this is = = not toml")
    with pytest.raises(ConfigError, match=r"\.orchestra\.toml"):
        load_settings(cwd=tmp_path, config_dir=tmp_path / "none")


def test_executable_override_is_parsed(tmp_path: Path) -> None:
    write(
        tmp_path / PROJECT_FILE_NAME,
        "[providers.antigravity]\nexecutable = ['C:/py/python.exe', 'fake_agy.py']\n",
    )
    settings = load_settings(cwd=tmp_path, config_dir=tmp_path / "none")
    assert settings.providers.antigravity.executable == ("C:/py/python.exe", "fake_agy.py")


def test_state_dir_defaults_to_platform_location(tmp_path: Path) -> None:
    assert Settings().resolved_state_dir() == paths.state_dir()
    assert Settings(state_dir=tmp_path).resolved_state_dir() == tmp_path


def test_deep_merge_replaces_scalars_and_merges_tables() -> None:
    merged = deep_merge({"a": {"x": 1, "y": 2}, "b": 1}, {"a": {"y": 3}, "b": {"z": 1}})
    assert merged == {"a": {"x": 1, "y": 3}, "b": {"z": 1}}


class TestPaths:
    def test_env_overrides_win(self) -> None:
        env = {"ORCHESTRA_CONFIG_DIR": "/c", "ORCHESTRA_STATE_DIR": "/s", "APPDATA": "/a"}
        assert paths.config_dir(env, windows=True) == Path("/c")
        assert paths.state_dir(env, windows=True) == Path("/s")

    def test_windows_locations(self) -> None:
        env = {"APPDATA": "/roaming", "LOCALAPPDATA": "/local"}
        assert paths.config_dir(env, windows=True) == Path("/roaming/ai-orchestra")
        assert paths.state_dir(env, windows=True) == Path("/local/ai-orchestra")

    def test_xdg_locations(self) -> None:
        env = {"XDG_CONFIG_HOME": "/xc", "XDG_STATE_HOME": "/xs", "HOME": "/h"}
        assert paths.config_dir(env, windows=False) == Path("/xc/ai-orchestra")
        assert paths.state_dir(env, windows=False) == Path("/xs/ai-orchestra")

    def test_home_fallbacks(self) -> None:
        env = {"HOME": "/h"}
        assert paths.config_dir(env, windows=False) == Path("/h/.config/ai-orchestra")
        assert paths.state_dir(env, windows=False) == Path("/h/.local/state/ai-orchestra")
