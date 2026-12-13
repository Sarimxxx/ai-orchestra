"""Layered TOML configuration, validated with pydantic.

Layers, later wins (tables are merged key by key):

1. built-in defaults (the model defaults below);
2. user file ``<config_dir>/config.toml``;
3. project file ``<cwd>/.orchestra.toml``.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from orchestra.core import paths
from orchestra.core.errors import ConfigError

USER_FILE_NAME = "config.toml"
PROJECT_FILE_NAME = ".orchestra.toml"


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProviderSettings(_Section):
    enabled: bool = True
    #: Absolute path to the CLI plus optional leading arguments; ``None`` = auto-resolve.
    executable: tuple[str, ...] | None = None
    timeout_s: float = Field(default=900.0, gt=0)
    idle_timeout_s: float | None = Field(default=300.0, gt=0)


class Providers(_Section):
    claude_code: ProviderSettings = ProviderSettings()
    codex: ProviderSettings = ProviderSettings()
    antigravity: ProviderSettings = ProviderSettings()


class Settings(_Section):
    providers: Providers = Providers()
    state_dir: Path | None = None
    max_output_mb: int = Field(default=32, ge=1, le=512)

    def resolved_state_dir(self) -> Path:
        return self.state_dir if self.state_dir is not None else paths.state_dir()


def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    """Merge ``override`` into ``base``; nested tables merge, everything else replaces."""
    merged = dict(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, Mapping) and isinstance(value, Mapping):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc


def config_files(*, cwd: Path | None = None, config_dir: Path | None = None) -> list[Path]:
    """The candidate files in the order they are applied."""
    user = (config_dir if config_dir is not None else paths.config_dir()) / USER_FILE_NAME
    project = (cwd if cwd is not None else Path.cwd()) / PROJECT_FILE_NAME
    return [user, project]


def load_settings(*, cwd: Path | None = None, config_dir: Path | None = None) -> Settings:
    merged: dict[str, Any] = {}
    sources: list[str] = []
    for path in config_files(cwd=cwd, config_dir=config_dir):
        layer = _read_toml(path)
        if layer:
            merged = deep_merge(merged, layer)
            sources.append(str(path))
    try:
        return Settings.model_validate(merged)
    except ValidationError as exc:
        where = ", ".join(sources) or "defaults"
        raise ConfigError(f"invalid configuration ({where}):\n{exc}") from exc
