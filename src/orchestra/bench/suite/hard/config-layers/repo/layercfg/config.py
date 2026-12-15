"""The merged configuration."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from layercfg import sources
from layercfg.tree import merge

LAYERS = ("default", "user", "project", "env", "cli")


@dataclass
class Config:
    data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)

    def get(self, key: str) -> Any:
        node: Any = self.data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                raise KeyError(key)
            node = node[part]
        return node


def load(
    user: str | Path | None = None,
    project: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    overrides: Iterable[str] = (),
) -> Config:
    layers = [
        sources.defaults(),
        sources.from_file(user),
        sources.from_file(project),
        sources.from_env(env or {}),
        sources.from_overrides(overrides),
    ]
    data: dict[str, Any] = {}
    for layer in layers:
        data = merge(data, layer)
    return Config(data)
