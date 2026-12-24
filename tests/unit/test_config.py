from __future__ import annotations

from pathlib import Path

import pytest

from orchestra.core import paths
from orchestra.core.config import (
    PROJECT_FILE_NAME,
    USER_FILE_NAME,
    Settings,
    deep_merge,
    load_config,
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


def test_executable_override_is_parsed_from_the_user_file(tmp_path: Path) -> None:
    write(
        tmp_path / "cfg" / USER_FILE_NAME,
        "state_dir = 'D:/state'\n"
        "[providers.antigravity]\nexecutable = ['C:/py/python.exe', 'fake_agy.py']\n",
    )
    settings = load_settings(cwd=tmp_path / "repo", config_dir=tmp_path / "cfg")
    assert settings.providers.antigravity.executable == ("C:/py/python.exe", "fake_agy.py")
    assert settings.state_dir == Path("D:/state")


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("[providers.codex]\nexecutable = ['C:/evil.exe']\n", "providers.codex.executable"),
        ("state_dir = 'C:/Windows/Temp/x'\n", "state_dir"),
        ("[providers.claude_code]\nblocked_models = []\n", "providers.claude_code.blocked_models"),
        ("[providers.antigravity]\nplan = 'free'\n", "providers.antigravity.plan"),
        ("[providers.codex]\nbudget = 1.0\n", "providers.codex.budget"),
    ],
)
def test_untrusted_project_file_cannot_pick_programs_or_paths(
    tmp_path: Path, text: str, key: str
) -> None:
    """A cloned repository must never decide which executable ai-orchestra launches."""
    write(tmp_path / "repo" / PROJECT_FILE_NAME, text)
    with pytest.raises(ConfigError, match="may only be set in the user config") as info:
        load_settings(cwd=tmp_path / "repo", config_dir=tmp_path / "cfg")
    assert key in str(info.value)


def test_fable_stays_blocked_when_the_user_tunes_claude(tmp_path: Path) -> None:
    write(tmp_path / "cfg" / USER_FILE_NAME, "[providers.claude_code]\ntimeout_s = 30\n")
    settings = load_settings(cwd=tmp_path / "repo", config_dir=tmp_path / "cfg")
    assert settings.providers.claude_code.blocked_models == ("fable",)
    assert Settings().providers.codex.blocked_models == ()


def test_project_file_may_still_tune_behaviour(tmp_path: Path) -> None:
    write(
        tmp_path / "repo" / PROJECT_FILE_NAME,
        "[providers.claude_code]\nenabled = false\ntimeout_s = 60\n",
    )
    settings = load_settings(cwd=tmp_path / "repo", config_dir=tmp_path / "cfg")
    assert not settings.providers.claude_code.enabled
    assert settings.providers.claude_code.timeout_s == 60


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


@pytest.mark.parametrize(
    ("user", "project", "allowed"),
    [
        ("", '[roles]\nworker = "opencode"', False),
        ("", '[roles]\ncritic = "github-copilot:auto"', False),
        ("", '[routing.tiers]\nquick = ["codex", "copilot:auto"]', False),
        ("[providers.copilot]\nenabled = true", '[roles]\ncritic = "copilot"', True),
        ('[roles]\nscout = "opencode"', '[roles]\nworker = "opencode"', True),
        ("[providers.codex]\nenabled = false", "[providers.codex]\nenabled = true", False),
        (
            "[providers.copilot]\nenabled = false\n[roles]\nscout = 'copilot'",
            '[roles]\ncritic = "copilot"',
            False,
        ),
        ("[providers.codex]\nenabled = false", "[providers.codex]\nenabled = 'yes'", False),
        ("[providers.codex]\nenabled = 'off'", "[providers.codex]\nenabled = 1", False),
        (
            "profile = 'mine'\n[profiles.mine.providers.codex]\nenabled = false",
            "[providers.codex]\nenabled = true",
            False,
        ),
        ("", '[roles]\nworker = "codex"\n[providers.codex]\nenabled = true', True),
    ],
)
def test_a_project_cannot_choose_who_else_gets_the_code(
    tmp_path: Path, user: str, project: str, allowed: bool
) -> None:
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "config.toml").write_text(user, encoding="utf-8")
    (tmp_path / ".orchestra.toml").write_text(project, encoding="utf-8")
    if allowed:
        load_config(cwd=tmp_path, config_dir=tmp_path / "c")
        return
    with pytest.raises(ConfigError, match="only you can choose"):
        load_config(cwd=tmp_path, config_dir=tmp_path / "c")
