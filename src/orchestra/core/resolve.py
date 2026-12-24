"""Locate provider CLIs and map npm shims to the native binaries inside them (ADR 0003).

Resolution order on Windows for ``name``:

1. an explicit override from configuration;
2. ``PATH``, in order: a native ``name.exe`` wins; a shim (``name.cmd``/``name.ps1``/``name``)
   is mapped through the known npm package layout next to it;
3. well-known install locations (``%APPDATA%\\npm`` layouts, ``%LOCALAPPDATA%\\agy\\bin``);
4. Microsoft Store execution aliases (``...\\Microsoft\\WindowsApps``) last.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from orchestra.core.errors import ExecutableNotFoundError

_SHIM_SUFFIXES = ("", ".cmd", ".ps1", ".bat")


@dataclass(frozen=True, slots=True)
class NpmLayout:
    """Where a native binary lives inside an npm package, relative to the package root."""

    package: tuple[str, ...]
    binaries: tuple[tuple[str, ...], ...]


#: Verified on 2026-12-13 with claude 2.1.346 and codex 0.177.4; copilot 1.0.127 on
#: 2026-12-16.
NPM_LAYOUTS: Mapping[str, NpmLayout] = {
    "claude": NpmLayout(
        package=("@anthropic-ai", "claude-code"),
        binaries=(("bin", "claude.exe"),),
    ),
    "codex": NpmLayout(
        package=("@openai", "codex"),
        binaries=(
            (
                "node_modules", "@openai", "codex-win32-x64",
                "vendor", "x86_64-pc-windows-msvc", "bin", "codex.exe",
            ),
            (
                "node_modules", "@openai", "codex-win32-arm64",
                "vendor", "aarch64-pc-windows-msvc", "bin", "codex.exe",
            ),
            (
                "..", "codex-win32-x64",
                "vendor", "x86_64-pc-windows-msvc", "bin", "codex.exe",
            ),
            (
                "..", "codex-win32-arm64",
                "vendor", "aarch64-pc-windows-msvc", "bin", "codex.exe",
            ),
        ),
    ),
    "copilot": NpmLayout(
        package=("@github", "copilot"),
        binaries=(
            ("node_modules", "@github", "copilot-win32-x64", "copilot.exe"),
            ("node_modules", "@github", "copilot-win32-arm64", "copilot.exe"),
            ("..", "copilot-win32-x64", "copilot.exe"),
            ("..", "copilot-win32-arm64", "copilot.exe"),
        ),
    ),
    # opencode 1.19.6: the platform package, never opencode-ai/bin (a stub if npm skipped
    # the postinstall script).
    "opencode": NpmLayout(
        package=("opencode-ai",),
        binaries=(
            ("node_modules", "opencode-windows-x64", "bin", "opencode.exe"),
            ("node_modules", "opencode-windows-x64-baseline", "bin", "opencode.exe"),
            ("node_modules", "opencode-windows-arm64", "bin", "opencode.exe"),
            ("..", "opencode-windows-x64", "bin", "opencode.exe"),
            ("..", "opencode-windows-x64-baseline", "bin", "opencode.exe"),
            ("..", "opencode-windows-arm64", "bin", "opencode.exe"),
        ),
    ),
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Executable:
    """A resolved CLI: the native binary plus arguments that must precede the user's."""

    name: str
    path: Path
    prefix_args: tuple[str, ...] = ()
    via: str = "path"
    package_root: Path | None = None

    def argv(self, *args: str) -> tuple[str, ...]:
        return (str(self.path), *self.prefix_args, *args)


def resolve_executable(
    name: str,
    *,
    override: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    windows: bool = sys.platform == "win32",
) -> Executable:
    """Find ``name``; raise :class:`ExecutableNotFoundError` listing every place tried."""
    env = os.environ if environ is None else environ
    if override:
        path = Path(override[0])
        if not path.is_absolute() or not path.is_file():
            raise ExecutableNotFoundError(name, [f"override {override[0]!r}"])
        return Executable(name, path, tuple(override[1:]), via="override")
    if windows:
        return _resolve_windows(name, env)
    return _resolve_posix(name, env)


def _resolve_windows(name: str, env: Mapping[str, str]) -> Executable:
    tried: list[str] = []
    deferred_aliases: list[Path] = []
    for directory in _path_dirs(env, windows=True):
        exe = directory / f"{name}.exe"
        if exe.is_file():
            if _is_store_alias_dir(directory):
                deferred_aliases.append(exe)
                continue
            return Executable(name, exe, via="path")
        if any((directory / f"{name}{suffix}").is_file() for suffix in _SHIM_SUFFIXES):
            tried.append(str(directory))
            found = _from_npm_dir(name, directory)
            if found is not None:
                return found
    for directory in _well_known_dirs(name, env):
        tried.append(str(directory))
        exe = directory / f"{name}.exe"
        if exe.is_file():
            return Executable(name, exe, via="known-location")
        found = _from_npm_dir(name, directory)
        if found is not None:
            return found
    if deferred_aliases:
        return Executable(name, deferred_aliases[0], via="store-alias")
    raise ExecutableNotFoundError(name, tried or ["PATH"])


def _resolve_posix(name: str, env: Mapping[str, str]) -> Executable:
    found = shutil.which(name, path=env.get("PATH"))
    if found:
        return Executable(name, Path(found), via="path")
    tried = ["PATH"]
    home = env.get("HOME")
    if home:
        candidate = Path(home) / ".local" / "bin" / name
        tried.append(str(candidate.parent))
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return Executable(name, candidate, via="known-location")
    raise ExecutableNotFoundError(name, tried)


def _from_npm_dir(name: str, shim_dir: Path) -> Executable | None:
    layout = NPM_LAYOUTS.get(name)
    if layout is None:
        return None
    package_root = shim_dir.joinpath("node_modules", *layout.package)
    for relative in layout.binaries:
        candidate = package_root.joinpath(*relative)
        if candidate.is_file():
            return Executable(
                name, Path(os.path.normpath(candidate)), via="npm-shim", package_root=package_root
            )
    return None


def _path_dirs(env: Mapping[str, str], *, windows: bool) -> list[Path]:
    raw = env.get("PATH") or env.get("Path") or ""
    separator = ";" if windows else os.pathsep
    seen: set[str] = set()
    result: list[Path] = []
    for part in raw.split(separator):
        entry = part.strip().strip('"')
        if not entry:
            continue
        key = entry.lower() if windows else entry
        if key not in seen:
            seen.add(key)
            result.append(Path(entry))
    return result


def _well_known_dirs(name: str, env: Mapping[str, str]) -> list[Path]:
    dirs: list[Path] = []
    appdata = env.get("APPDATA")
    if appdata and name in NPM_LAYOUTS:
        dirs.append(Path(appdata) / "npm")
    local = env.get("LOCALAPPDATA")
    if local and name == "agy":
        dirs.append(Path(local) / "agy" / "bin")
    return dirs


def _is_store_alias_dir(directory: Path) -> bool:
    parts = [part.lower() for part in PureWindowsPath(str(directory)).parts]
    return len(parts) >= 2 and parts[-2:] == ["microsoft", "windowsapps"]
