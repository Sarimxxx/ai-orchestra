"""The project an operation works on, and the settings that apply to it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from orchestra.core import config


@dataclass(frozen=True, slots=True)
class Project:
    """A folder the agents work in. Its ``.orchestra.toml`` is the project layer of
    the settings, so the folder chosen in a window or an MCP call decides both where
    agents work and which project settings apply; nothing depends on the process's
    current directory, which a long-lived host shares between operations."""

    root: Path
    #: A named profile from the user config (``None``: the user config's default).
    profile: str | None = None

    @classmethod
    def at(cls, folder: Path | None, *, profile: str | None = None) -> Project:
        """``folder`` or, when ``None``, the current directory (the CLI's ``--cwd``)."""
        return cls((folder or Path.cwd()).resolve(), profile)

    def load(self, overrides: Mapping[str, Any] | None = None) -> config.LoadedConfig:
        return config.load_config(profile=self.profile, overrides=overrides, cwd=self.root)

    def settings(self, overrides: Mapping[str, Any] | None = None) -> config.Settings:
        return self.load(overrides).settings
