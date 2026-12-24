"""Verification commands for non-Python projects (phase 10, step A.3)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from orchestra.core.errors import OrchestraError
from orchestra.workspace import _resolve_argv, detect_commands, verify

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows .cmd shims")


@pytest.fixture(autouse=True)
def _native_build_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """Detection tests assume real mvn/gradle executables; R12 has its own test."""
    from orchestra import workspace

    monkeypatch.setattr(workspace, "_runs_natively", lambda _tool: True)


def _detect(root: Path) -> list[list[str]]:
    return asyncio.run(detect_commands(root, root))


def _package(root: Path, test: str | None, **extra: object) -> None:
    manifest: dict[str, object] = {"name": "demo", **extra}
    if test is not None:
        manifest["scripts"] = {"test": test}
    (root / "package.json").write_bytes(json.dumps(manifest).encode("utf-8"))


@pytest.mark.parametrize(
    ("marker", "expected"),
    [
        ("Cargo.toml", ["cargo", "test"]),
        ("go.mod", ["go", "test", "./..."]),
        ("App.sln", ["dotnet", "test"]),
        ("App.slnx", ["dotnet", "test"]),
        ("Lib.CSPROJ", ["dotnet", "test"]),
        ("pom.xml", ["mvn", "-B", "test"]),
        ("build.gradle.kts", ["gradle", "test"]),
        ("settings.gradle", ["gradle", "test"]),
        ("deno.jsonc", ["deno", "test"]),
    ],
)
def test_root_markers(tmp_path: Path, marker: str, expected: list[str]) -> None:
    (tmp_path / marker).write_bytes(b"")
    assert _detect(tmp_path) == [expected]


@pytest.mark.parametrize(
    ("lockfile", "expected"),
    [
        (None, ["npm", "test"]),
        ("package-lock.json", ["npm", "test"]),
        ("yarn.lock", ["yarn", "test"]),
        ("pnpm-lock.yaml", ["pnpm", "test"]),
        ("bun.lock", ["bun", "run", "test"]),  # `bun test` would be Bun's own runner
        ("bun.lockb", ["bun", "run", "test"]),
    ],
)
def test_package_manager_from_lockfile(
    tmp_path: Path, lockfile: str | None, expected: list[str]
) -> None:
    _package(tmp_path, "vitest run")
    if lockfile:
        (tmp_path / lockfile).write_bytes(b"")
    assert _detect(tmp_path) == [expected]


def test_package_manager_field_without_lockfile(tmp_path: Path) -> None:
    _package(tmp_path, "jest", packageManager="pnpm@9.1.0+sha256.abc")
    assert _detect(tmp_path) == [["pnpm", "test"]]
    _package(tmp_path, "jest", packageManager="evil@1.0.0")
    assert _detect(tmp_path) == [["npm", "test"]]  # unknown names fall back to npm


@pytest.mark.parametrize(
    "body",
    [
        None,  # no scripts at all
        "   ",
        'echo "Error: no test specified" && exit 1',  # what `npm init` writes
    ],
)
def test_package_json_without_a_real_test_script(tmp_path: Path, body: str | None) -> None:
    _package(tmp_path, body)
    assert _detect(tmp_path) == []


@pytest.mark.parametrize("raw", [b"{not json", b"[1, 2]", b'{"scripts": ["test"]}'])
def test_malformed_package_json_is_ignored(tmp_path: Path, raw: bytes) -> None:
    (tmp_path / "package.json").write_bytes(raw)
    assert _detect(tmp_path) == []


def test_package_json_with_a_bom(tmp_path: Path) -> None:
    """Windows editors save UTF-8 with a BOM; json.loads would reject it."""
    (tmp_path / "package.json").write_bytes(b"\xef\xbb\xbf" + b'{"scripts": {"test": "jest"}}')
    assert _detect(tmp_path) == [["npm", "test"]]


def test_deno_wins_over_package_json_and_maven_over_gradle(tmp_path: Path) -> None:
    _package(tmp_path, "jest")
    (tmp_path / "deno.json").write_bytes(b"{}")
    (tmp_path / "pom.xml").write_bytes(b"")
    (tmp_path / "build.gradle").write_bytes(b"")
    assert _detect(tmp_path) == [["deno", "test"], ["mvn", "-B", "test"]]


def test_polyglot_repository_runs_every_toolchain_python_first(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_bytes(b"")
    _package(tmp_path, "jest")
    (tmp_path / "Cargo.toml").write_bytes(b"")
    (tmp_path / "go.mod").write_bytes(b"")
    commands = _detect(tmp_path)
    assert commands[0][1:3] == ["-m", "pytest"]
    assert commands[1:] == [["npm", "test"], ["cargo", "test"], ["go", "test", "./..."]]


def test_project_launchers_and_nested_markers_are_not_used(tmp_path: Path) -> None:
    """gradlew/mvnw ship with the repository; only root markers count."""
    for name in ("gradlew", "gradlew.bat", "mvnw", "mvnw.cmd"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "Cargo.toml").write_bytes(b"")
    (tmp_path / "App.sln").mkdir()  # a directory with a project-like name
    assert _detect(tmp_path) == []


def test_missing_root_is_not_an_error(tmp_path: Path) -> None:
    assert _detect(tmp_path / "absent") == []


# ------------------------------------------------------------------ Windows npm shims
def _node_install(directory: Path, *, node: bool = True) -> Path:
    """A fake Node install: npm.cmd + npm-cli.js (+ node.exe) in ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "npm.cmd").write_bytes(b"@echo off\r\n")
    for tool, entry in (("npm", "npm-cli.js"), ("pnpm", "pnpm.cjs"), ("yarn", "yarn.js")):
        script = directory / "node_modules" / tool / "bin" / entry
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_bytes(b"")
    if node:
        (directory / "node.exe").write_bytes(b"")
    return directory


def _env(*dirs: Path) -> dict[str, str]:
    return {"PATH": ";".join(str(d) for d in dirs), "PATHEXT": ".COM;.EXE;.BAT;.CMD"}


@windows_only
def test_npm_shim_runs_as_node_and_entry_script(tmp_path: Path) -> None:
    install = _node_install(tmp_path / "nodejs")
    argv = _resolve_argv(["npm", "test"], [tmp_path / "repo"], environ=_env(install))
    script = install / "node_modules" / "npm" / "bin" / "npm-cli.js"
    assert argv == (str(install / "node.exe"), str(script), "test")


@windows_only
def test_pnpm_shim_uses_node_from_path(tmp_path: Path) -> None:
    """%APPDATA%\\npm holds pnpm.cmd but no node.exe: node comes from PATH."""
    node_dir = _node_install(tmp_path / "nodejs")
    global_dir = _node_install(tmp_path / "npm-global", node=False)
    (global_dir / "pnpm.cmd").write_bytes(b"")
    argv = _resolve_argv(["pnpm", "test"], [], environ=_env(global_dir, node_dir))
    assert argv[0] == str(node_dir / "node.exe")
    assert argv[1:] == (str(global_dir / "node_modules" / "pnpm" / "bin" / "pnpm.cjs"), "test")


@windows_only
@pytest.mark.parametrize("missing", ["entry", "node"])
def test_npm_shim_without_its_parts_is_refused(tmp_path: Path, missing: str) -> None:
    install = _node_install(tmp_path / "nodejs", node=missing != "node")
    if missing == "entry":
        (install / "node_modules" / "npm" / "bin" / "npm-cli.js").unlink()
    with pytest.raises(OrchestraError, match=r"\[verify\] commands"):
        _resolve_argv(["npm", "test"], [], environ=_env(install))


@windows_only
@pytest.mark.parametrize("name", ["mvn.cmd", "gradle.bat"])
def test_other_windows_scripts_are_refused_with_a_hint(tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_bytes(b"")
    with pytest.raises(OrchestraError, match="native programs only"):
        _resolve_argv([Path(name).stem, "test"], [], environ=_env(tmp_path))


@windows_only
def test_shim_inside_the_repository_is_refused(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    install = _node_install(repo / "tools")
    with pytest.raises(OrchestraError, match="inside the repository"):
        _resolve_argv(["npm", "test"], [repo], environ=_env(install))


@windows_only
def test_entry_script_inside_the_repository_is_refused(tmp_path: Path) -> None:
    """A node_modules junction into the repository must not smuggle code in."""
    install = _node_install(tmp_path / "nodejs")
    with pytest.raises(OrchestraError, match="inside the repository"):
        _resolve_argv(["npm", "test"], [install / "node_modules"], environ=_env(install))


# ------------------------------------------------------------------ environment
def test_toolchain_locations_reach_verification_but_secrets_do_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk"))
    monkeypatch.setenv("CARGO_HOME", str(tmp_path / "cargo"))
    monkeypatch.setenv("GOPROXY_TOKEN", "do-not-leak")  # denied by name even if similar
    monkeypatch.setenv("GOPROXY", "https://user:secret@proxy.example")  # URL with userinfo
    monkeypatch.setenv("HTTPS_PROXY", "http://user:secret@proxy.example:8080")  # host stays
    names = ("JAVA_HOME", "CARGO_HOME", "GOPROXY_TOKEN", "GOPROXY", "HTTPS_PROXY")
    probe = f"import os; print(*(os.environ.get(n) for n in {names!r}))"
    result = asyncio.run(verify(tmp_path, [[sys.executable, "-c", probe]], timeout_s=30))
    assert result.passed
    assert "secret" not in result.log
    expected = f"{tmp_path / 'jdk'} {tmp_path / 'cargo'} None None http://proxy.example:8080"
    assert expected in result.log


def test_windows_build_scripts_are_not_autodetected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """audit R12: mvn.cmd/gradle.bat would fail every run; skip them, keep mvn.exe."""
    from orchestra import workspace

    monkeypatch.undo()  # the real _runs_natively
    monkeypatch.setattr(sys, "platform", "win32")
    found = {"mvn": Path("C:/maven/bin/mvn.cmd"), "gradle": Path("C:/gradle/bin/gradle.exe")}
    monkeypatch.setattr(workspace, "which_on_path", lambda name, _environ=None: found[name])
    assert not workspace._runs_natively("mvn")
    assert workspace._runs_natively("gradle")
    monkeypatch.setattr(sys, "platform", "linux")
    assert workspace._runs_natively("mvn")
