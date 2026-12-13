"""Per-user locations. Overridable with ``ORCHESTRA_CONFIG_DIR`` / ``ORCHESTRA_STATE_DIR``."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

APP_DIR_NAME = "ai-orchestra"


def config_dir(
    environ: Mapping[str, str] | None = None, *, windows: bool = sys.platform == "win32"
) -> Path:
    """User configuration: ``%APPDATA%\\ai-orchestra`` or ``$XDG_CONFIG_HOME/ai-orchestra``."""
    env = os.environ if environ is None else environ
    if override := env.get("ORCHESTRA_CONFIG_DIR"):
        return Path(override)
    if windows and (appdata := env.get("APPDATA")):
        return Path(appdata) / APP_DIR_NAME
    base = env.get("XDG_CONFIG_HOME") or str(_home(env) / ".config")
    return Path(base) / APP_DIR_NAME


def state_dir(
    environ: Mapping[str, str] | None = None, *, windows: bool = sys.platform == "win32"
) -> Path:
    """Runtime state: ``%LOCALAPPDATA%\\ai-orchestra`` or ``$XDG_STATE_HOME/ai-orchestra``."""
    env = os.environ if environ is None else environ
    if override := env.get("ORCHESTRA_STATE_DIR"):
        return Path(override)
    if windows and (local := env.get("LOCALAPPDATA")):
        return Path(local) / APP_DIR_NAME
    base = env.get("XDG_STATE_HOME") or str(_home(env) / ".local" / "state")
    return Path(base) / APP_DIR_NAME


def _home(env: Mapping[str, str]) -> Path:
    home = env.get("HOME") or env.get("USERPROFILE")
    return Path(home) if home else Path.home()
