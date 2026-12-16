from __future__ import annotations

import sys
from pathlib import Path

import pytest

from orchestra.core.errors import ExecutableNotFoundError
from orchestra.core.resolve import resolve_executable


def touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


@pytest.fixture
def npm_dir(tmp_path: Path) -> Path:
    """A fake %APPDATA%\\npm with shims and the real package layouts (2026-12-13)."""
    npm = tmp_path / "Roaming" / "npm"
    for name in ("claude", "codex"):
        for suffix in ("", ".cmd", ".ps1"):
            touch(npm / f"{name}{suffix}")
    touch(npm / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe")
    touch(
        npm.joinpath(
            "node_modules", "@openai", "codex", "node_modules", "@openai", "codex-win32-x64",
            "vendor", "x86_64-pc-windows-msvc", "bin", "codex.exe",
        )
    )  # fmt: skip
    return npm


def test_npm_shim_maps_to_native_claude(npm_dir: Path) -> None:
    exe = resolve_executable("claude", environ={"PATH": str(npm_dir)}, windows=True)
    assert exe.path.name == "claude.exe"
    assert exe.via == "npm-shim"
    assert exe.path.is_file()
    assert exe.package_root == npm_dir / "node_modules" / "@anthropic-ai" / "claude-code"


def test_npm_shim_maps_to_native_codex(npm_dir: Path) -> None:
    exe = resolve_executable("codex", environ={"PATH": str(npm_dir)}, windows=True)
    assert exe.path.name == "codex.exe"
    assert "codex-win32-x64" in exe.path.parts
    assert exe.via == "npm-shim"


def test_hoisted_codex_platform_package(tmp_path: Path) -> None:
    npm = tmp_path / "npm"
    touch(npm / "codex.cmd")
    touch(
        npm.joinpath(
            "node_modules", "@openai", "codex-win32-x64",
            "vendor", "x86_64-pc-windows-msvc", "bin", "codex.exe",
        )
    )  # fmt: skip
    (npm / "node_modules" / "@openai" / "codex").mkdir(parents=True)
    exe = resolve_executable("codex", environ={"PATH": str(npm)}, windows=True)
    assert exe.path.name == "codex.exe"
    assert ".." not in exe.path.parts


def test_native_exe_on_path_wins(tmp_path: Path) -> None:
    agy = touch(tmp_path / "agy" / "bin" / "agy.exe")
    exe = resolve_executable("agy", environ={"PATH": str(agy.parent)}, windows=True)
    assert exe.path == agy
    assert exe.via == "path"


def test_agy_found_in_known_location_when_not_on_path(tmp_path: Path) -> None:
    local = tmp_path / "Local"
    agy = touch(local / "agy" / "bin" / "agy.exe")
    exe = resolve_executable("agy", environ={"PATH": "", "LOCALAPPDATA": str(local)}, windows=True)
    assert exe.path == agy
    assert exe.via == "known-location"


def test_npm_known_location_when_path_is_empty(npm_dir: Path) -> None:
    exe = resolve_executable(
        "claude", environ={"PATH": "", "APPDATA": str(npm_dir.parent)}, windows=True
    )
    assert exe.path.name == "claude.exe"


def test_store_alias_is_last_resort(tmp_path: Path, npm_dir: Path) -> None:
    alias = touch(tmp_path / "Local" / "Microsoft" / "WindowsApps" / "codex.exe")
    path = f"{alias.parent};{npm_dir}"
    exe = resolve_executable("codex", environ={"PATH": path}, windows=True)
    assert exe.via == "npm-shim"
    only_alias = resolve_executable("codex", environ={"PATH": str(alias.parent)}, windows=True)
    assert only_alias.via == "store-alias"


def test_shim_without_package_is_not_launched(tmp_path: Path) -> None:
    npm = tmp_path / "npm"
    touch(npm / "claude.cmd")
    with pytest.raises(ExecutableNotFoundError) as info:
        resolve_executable("claude", environ={"PATH": str(npm)}, windows=True)
    assert str(npm) in str(info.value)


def test_quoted_and_duplicate_path_entries(npm_dir: Path) -> None:
    path = f'"{npm_dir}";{npm_dir};;'
    exe = resolve_executable("claude", environ={"PATH": path}, windows=True)
    assert exe.path.name == "claude.exe"


def test_override_is_used_verbatim(tmp_path: Path) -> None:
    script = touch(tmp_path / "fake_codex.py")
    exe = resolve_executable("codex", override=[sys.executable, str(script)])
    assert exe.via == "override"
    assert exe.argv("exec", "-") == (sys.executable, str(script), "exec", "-")


def test_bad_override_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ExecutableNotFoundError, match="override"):
        resolve_executable("codex", override=[str(tmp_path / "missing.exe")])
    with pytest.raises(ExecutableNotFoundError, match="override"):
        resolve_executable("codex", override=["relative.exe"])


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX resolution")
def test_posix_uses_path_then_local_bin(tmp_path: Path) -> None:
    binary = tmp_path / "home" / ".local" / "bin" / "agy"
    touch(binary).chmod(0o755)
    exe = resolve_executable("agy", environ={"PATH": "", "HOME": str(tmp_path / "home")})
    assert exe.path == binary
    on_path = resolve_executable("agy", environ={"PATH": str(binary.parent)})
    assert on_path.via == "path"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX resolution")
def test_posix_not_found_lists_locations(tmp_path: Path) -> None:
    with pytest.raises(ExecutableNotFoundError, match=r"\.local"):
        resolve_executable("agy", environ={"PATH": "", "HOME": str(tmp_path)})


def test_npm_shim_maps_to_native_copilot(tmp_path: Path) -> None:
    """@github/copilot 1.0.127: the exe sits at the root of the platform package."""
    npm = tmp_path / "npm"
    touch(npm / "copilot.ps1")
    touch(
        npm.joinpath(
            "node_modules", "@github", "copilot", "node_modules", "@github",
            "copilot-win32-x64", "copilot.exe",
        )
    )  # fmt: skip
    exe = resolve_executable("copilot", environ={"PATH": str(npm)}, windows=True)
    assert exe.path.name == "copilot.exe"
    assert exe.via == "npm-shim"
    assert "copilot-win32-x64" in exe.path.parts


def test_npm_shim_maps_to_native_opencode_not_the_stub(tmp_path: Path) -> None:
    """opencode-ai 1.19.6: bin/opencode.exe is a stub until postinstall copies the binary."""
    npm = tmp_path / "npm"
    touch(npm / "opencode.cmd")
    touch(npm / "node_modules" / "opencode-ai" / "bin" / "opencode.exe")
    touch(
        npm.joinpath(
            "node_modules", "opencode-ai", "node_modules", "opencode-windows-x64-baseline",
            "bin", "opencode.exe",
        )
    )  # fmt: skip
    exe = resolve_executable("opencode", environ={"PATH": str(npm)}, windows=True)
    assert "opencode-windows-x64-baseline" in exe.path.parts
