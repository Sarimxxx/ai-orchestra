"""Reading each layer into a nested dict."""

from __future__ import annotations

import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from layercfg.errors import ConfigError
from layercfg.schema import SCHEMA
from layercfg.tree import flatten, unflatten

ENV_PREFIX = "APP_"


def defaults() -> dict[str, Any]:
    return unflatten({key: setting.default for key, setting in SCHEMA.items()})


def from_file(path: str | Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    path = Path(path).expanduser()
    if not path.is_file():
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from None
    checked = {}
    for key, value in flatten(data).items():
        setting = SCHEMA.get(key)
        if setting is None:
            raise ConfigError(f"{path}: unknown setting {key}")
        checked[key] = setting.check(value, str(path))
    return unflatten(checked)


def from_env(env: Mapping[str, str]) -> dict[str, Any]:
    flat = {}
    for name, value in env.items():
        if name.startswith(ENV_PREFIX):
            key = name[len(ENV_PREFIX) :].lower().replace("__", ".")
            flat[key] = value
    return unflatten(flat)


def from_overrides(overrides: Iterable[str]) -> dict[str, Any]:
    flat = {}
    for item in overrides:
        key, sep, text = item.partition("=")
        key = key.strip()
        if not sep:
            raise ConfigError(f"--set: expected key=value, got {item!r}")
        setting = SCHEMA.get(key)
        if setting is None:
            raise ConfigError(f"--set: unknown setting {key}")
        flat[key] = setting.parse(text, "--set")
    return unflatten(flat)
