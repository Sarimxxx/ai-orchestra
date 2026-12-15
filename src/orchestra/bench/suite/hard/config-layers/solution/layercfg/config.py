"""The merged configuration."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from layercfg import sources
from layercfg.schema import SCHEMA
from layercfg.tree import flatten, merge

LAYERS = ("default", "user", "project", "env", "cli")


@dataclass
class Config:
    data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    #: (layer name, the dotted keys that layer set), lowest layer first.
    layers: list[tuple[str, set[str]]] = field(default_factory=list)

    def get(self, key: str) -> Any:
        node: Any = self.data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                raise KeyError(key)
            node = node[part]
        return node

    def origin(self, key: str) -> str:
        """The highest layer that set ``key`` (README.md, "Origin")."""
        if key not in SCHEMA:
            raise KeyError(key)
        for name, keys in reversed(self.layers):
            if key in keys:
                return name
        raise KeyError(key)  # pragma: no cover - the default layer sets every key


def load(
    user: str | Path | None = None,
    project: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    overrides: Iterable[str] = (),
) -> Config:
    warnings: list[str] = []
    layers = [
        sources.defaults(),
        sources.from_file(user),
        sources.from_file(project),
        sources.from_env(env or {}, warnings),
        sources.from_overrides(overrides),
    ]
    data: dict[str, Any] = {}
    for layer in layers:
        data = merge(data, layer)
    return Config(
        data,
        warnings,
        [(name, set(flatten(layer))) for name, layer in zip(LAYERS, layers, strict=True)],
    )
