"""Layered TOML configuration, validated with pydantic.

Layers, later wins (tables are merged key by key):

1. built-in defaults (the model defaults below);
2. user file ``<config_dir>/config.toml``;
3. project file ``<cwd>/.orchestra.toml``.

A project file comes with whatever repository the user happens to be in, so it is
untrusted: it may tune behaviour (timeouts, enabled providers) but must not choose which
programs ai-orchestra launches or where it writes. Such keys are accepted only from the
user file; in a project file they are an error, never silently honoured.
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
#: Keys a repository must not control: which programs run and which paid models unlock.
_USER_ONLY_PROVIDER_KEYS = ("executable", "blocked_models")


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProviderSettings(_Section):
    enabled: bool = True
    #: Absolute path to the CLI plus optional leading arguments; ``None`` = auto-resolve.
    executable: tuple[str, ...] | None = None
    timeout_s: float = Field(default=900.0, gt=0)
    idle_timeout_s: float | None = Field(default=300.0, gt=0)
    #: Model ids (case-insensitive substrings) that are never run — e.g. models billed
    #: outside the subscription (ADR 0002).
    blocked_models: tuple[str, ...] = ()


class ClaudeCodeSettings(ProviderSettings):
    #: Fable is not included in Claude Pro: it bills usage credits from the first request.
    #: The default lives on the type so a partial user table keeps it.
    blocked_models: tuple[str, ...] = ("fable",)


class Providers(_Section):
    claude_code: ClaudeCodeSettings = ClaudeCodeSettings()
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


def user_only_keys(layer: Mapping[str, Any]) -> list[str]:
    """Security-sensitive keys present in ``layer`` that only the user file may set."""
    found = ["state_dir"] if "state_dir" in layer else []
    providers = layer.get("providers")
    if isinstance(providers, Mapping):
        found += [
            f"providers.{name}.{key}"
            for name, section in providers.items()
            if isinstance(section, Mapping)
            for key in _USER_ONLY_PROVIDER_KEYS
            if key in section
        ]
    return found


def config_files(*, cwd: Path | None = None, config_dir: Path | None = None) -> list[Path]:
    """The candidate files in the order they are applied."""
    user = (config_dir if config_dir is not None else paths.config_dir()) / USER_FILE_NAME
    project = (cwd if cwd is not None else Path.cwd()) / PROJECT_FILE_NAME
    return [user, project]


def load_settings(*, cwd: Path | None = None, config_dir: Path | None = None) -> Settings:
    user_file, project_file = config_files(cwd=cwd, config_dir=config_dir)
    merged: dict[str, Any] = {}
    sources: list[str] = []
    for path in (user_file, project_file):
        layer = _read_toml(path)
        if not layer:
            continue
        if path is project_file and (forbidden := user_only_keys(layer)):
            raise ConfigError(
                f"{path}: {', '.join(forbidden)} may only be set in the user config "
                f"({user_file}); a repository must not choose which programs ai-orchestra "
                "runs or where it writes"
            )
        merged = deep_merge(merged, layer)
        sources.append(str(path))
    try:
        return Settings.model_validate(merged)
    except ValidationError as exc:
        where = ", ".join(sources) or "defaults"
        raise ConfigError(f"invalid configuration ({where}):\n{exc}") from exc
