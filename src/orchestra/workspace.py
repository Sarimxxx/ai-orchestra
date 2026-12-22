"""Isolated workspaces for runs that change code, and verification commands.

Every writing run works in its own ``git worktree`` on a fresh branch
``orchestra/<run-id>-<slug>`` created from ``HEAD``. The user's working tree is never
touched; only the controller commits, and only inside the run's worktree. The user
reviews and merges the branch themselves.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from orchestra.core.env import build_child_env, strip_proxy_credentials
from orchestra.core.errors import OrchestraError
from orchestra.core.process import ProcessResult, ProcessSpec, run_process
from orchestra.core.resolve import resolve_executable

MAX_LOG_CHARS = 20_000
#: Build/test by-products never committed, even in repositories without a .gitignore.
JUNK_PATHSPECS = (
    ":(exclude,glob)**/__pycache__/**",
    ":(exclude,glob)**/*.pyc",
    ":(exclude,glob)**/.pytest_cache/**",
    ":(exclude,glob)**/.mypy_cache/**",
    ":(exclude,glob)**/.ruff_cache/**",
    ":(exclude,glob)**/node_modules/**",
)
#: Where the user's toolchains live (no credentials): kept for verification commands so a
#: custom JAVA_HOME or CARGO_HOME still works. The env deny pass applies on top. Only
#: local paths belong here: a URL variable such as GOPROXY may carry ``user:token@`` and
#: verification runs agent-written code.
TOOLCHAIN_VARS = (
    "JAVA_HOME",
    "MAVEN_HOME",
    "M2_HOME",
    "GRADLE_HOME",
    "GRADLE_USER_HOME",
    "GOPATH",
    "GOROOT",
    "GOMODCACHE",
    "GOCACHE",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "DOTNET_ROOT",
    "NUGET_PACKAGES",
    "DENO_DIR",
    "BUN_INSTALL",
)
#: Retries of `git worktree add` while another process holds a git lock.
_LOCK_RETRIES = 3
_SLUG = re.compile(r"[^a-z0-9]+")


async def git(cwd: Path, *args: str, timeout_s: float = 120.0) -> ProcessResult:
    exe = resolve_executable("git")
    spec = ProcessSpec(argv=exe.argv(*args), env=build_child_env(), cwd=cwd, timeout_s=timeout_s)
    return await run_process(spec)


async def _git_ok(cwd: Path, *args: str) -> str:
    result = await git(cwd, *args)
    if not result.ok:
        raise OrchestraError(f"git {' '.join(args[:2])} failed: {result.stderr_text.strip()}")
    return result.stdout_text.strip()


def slugify(text: str, limit: int = 32) -> str:
    slug = _SLUG.sub("-", text.lower()).strip("-")
    return (slug[:limit].rstrip("-") or "task") if slug else "task"


@dataclass(frozen=True, slots=True)
class Workspace:
    repo: Path
    path: Path
    branch: str
    base: str
    #: The worktree's git admin directory, found from the repository side. The ``.git``
    #: file inside the worktree is the agent's to rewrite (``gitdir:`` → a fake dir with
    #: ``core.fsmonitor``), so the controller never follows it (audit R2).
    gitdir: Path | None = None


async def worktree_gitdir(repo: Path, path: Path) -> Path:
    """The admin directory ``<common>/worktrees/<name>`` whose own ``gitdir`` file (in
    the repository, out of the agent's reach) points back to ``path``."""
    common = Path(await _git_ok(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    # Resolve only what the controller made (the worktree folder), never the final
    # `.git` component: the agent could turn that into a link to another worktree.
    target = _same_path(path.resolve() / ".git")
    found = []
    for admin in sorted((common / "worktrees").glob("*")):
        try:
            pointer = Path((admin / "gitdir").read_text(encoding="utf-8").strip())
        except OSError:
            continue
        if _same_path(pointer.parent.resolve() / pointer.name) == target:
            found.append(admin)
    if len(found) != 1:  # none, or ambiguous: fail closed
        raise OrchestraError(f"no single git admin directory for worktree {path}")
    return found[0]


def _same_path(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


async def _wt_git(workspace: Workspace, *args: str) -> str:
    """git in the worktree with its admin dir pinned and fsmonitor off."""
    gitdir = workspace.gitdir or await worktree_gitdir(workspace.repo, workspace.path)
    pinned = (
        f"--git-dir={gitdir}",
        f"--work-tree={workspace.path}",
        "-c",
        "core.fsmonitor=false",
    )
    result = await git(workspace.path, *pinned, *args)
    if not result.ok:
        raise OrchestraError(f"git {' '.join(args[:2])} failed: {result.stderr_text.strip()}")
    return result.stdout_text.strip()


async def repo_root(cwd: Path) -> Path:
    try:
        return Path(await _git_ok(cwd, "rev-parse", "--show-toplevel"))
    except OrchestraError as exc:
        raise OrchestraError(f"{cwd} is not inside a git repository: {exc}") from exc


async def create_workspace(repo: Path, root: Path, run_id: int, task: str) -> Workspace:
    base = await _git_ok(repo, "rev-parse", "HEAD")
    stem = f"orchestra/{run_id}-{slugify(task)}"
    branch, number = stem, 1
    while (await git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")).ok:
        number += 1  # run ids restart if the state database is recreated
        branch = f"{stem}-{number}"
    path = root / f"run-{run_id}" if number == 1 else root / f"run-{run_id}-{number}"
    if path.exists():
        raise OrchestraError(f"workspace {path} already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(_LOCK_RETRIES + 1):
        added = await git(repo, "worktree", "add", "-b", branch, str(path), base)
        if added.ok:
            break
        # another orchestra process on this repository holds a git lock (audit R13)
        if attempt == _LOCK_RETRIES or ".lock" not in added.stderr_text:
            raise OrchestraError(f"git worktree add failed: {added.stderr_text.strip()}")
        await asyncio.sleep(0.5 * (attempt + 1))
    return Workspace(repo, path, branch, base, await worktree_gitdir(repo, path))


async def has_uncommitted_changes(repo: Path) -> bool:
    return bool(await _git_ok(repo, "status", "--porcelain"))


async def _stage(workspace: Workspace) -> None:
    await _wt_git(workspace, "add", "-A", "--", ".", *JUNK_PATHSPECS)


async def workspace_diff(workspace: Workspace) -> str:
    await _stage(workspace)
    return await _wt_git(
        workspace, "diff", "--cached", "--no-color", "--no-ext-diff", workspace.base
    )


async def workspace_tree(workspace: Workspace) -> str:
    """The git tree id of the worktree's content, as :func:`commit` would record it."""
    await _stage(workspace)
    return await _wt_git(workspace, "write-tree")


async def head_commit(workspace: Workspace) -> tuple[str, str]:
    """Full ids of the worktree's last commit and of its tree."""
    commit_id, tree = (await _wt_git(workspace, "rev-parse", "HEAD", "HEAD^{tree}")).split()
    return commit_id, tree


async def commit(workspace: Workspace, message: str) -> str | None:
    """Commit the worktree's changes; ``None`` if there was nothing to commit."""
    await _stage(workspace)
    if not await _wt_git(workspace, "diff", "--cached", "--name-only"):
        return None
    await _wt_git(workspace, "commit", "-q", "-m", message)
    return await _wt_git(workspace, "rev-parse", "--short", "HEAD")


async def branch_diff(repo: Path, base: str, branch: str) -> str:
    """What ``branch`` changed since ``base`` (a finished run's committed work)."""
    return await _git_ok(repo, "diff", "--no-color", "--no-ext-diff", base, branch, "--")


async def remove_workspace(workspace: Workspace) -> None:
    await git(workspace.repo, "worktree", "remove", "--force", str(workspace.path))


# ------------------------------------------------------------------ verification
@dataclass(frozen=True, slots=True)
class VerifyResult:
    passed: bool
    log: str
    commands: tuple[str, ...]

    #: Exit code of the first failing command (``None`` when everything passed).
    returncode: int | None = None
    #: The commands that ran to the end without a single test (:func:`ran_no_tests`).
    empty: tuple[str, ...] = ()
    #: Those of them whose runner found no test at all (pytest and unittest exit code 5).
    uncollected: tuple[str, ...] = ()

    @property
    def skipped(self) -> bool:
        return not self.commands

    @property
    def nothing_ran(self) -> bool:
        """Commands exist, but none of them had a test to run: neither good nor bad news."""
        return bool(self.commands) and len(self.empty) == len(self.commands)

    @property
    def no_tests(self) -> bool:
        """pytest exit 5 / "no tests ran": a failure that proves nothing."""
        if self.empty:  # told apart per command already
            return self.nothing_ran
        return self.returncode == 5 or "no tests ran" in self.log

    @property
    def proven(self) -> bool:
        """The commands passed and at least one of them ran tests (ADR 0015)."""
        return self.passed and len(self.empty) < len(self.commands)

    @property
    def outcome(self) -> Literal["passed", "failed", "no-tests"]:
        """What to tell a person: "passed" only when something was really checked."""
        if self.proven:
            return "passed"
        return "no-tests" if self.skipped or self.nothing_ran else "failed"

    @property
    def broken(self) -> str | None:
        """Why the check itself could not run (its test runner is missing), else ``None``.

        Such a failure says nothing about the code: repair rounds cannot fix it, and in
        `fix` mode it would pass for a reproduced bug (live smoke, 2026-12-17)."""
        if self.passed:
            return None
        for command in self.commands:
            parts = command.split()
            if "-m" in parts[:-1]:
                module = parts[parts.index("-m") + 1]
                if re.search(rf"No module named '?{re.escape(module)}'?", self.log):
                    return f"{module} is not installed for {parts[0]}"
        return None


#: JavaScript lockfiles and the package manager that owns each, checked in this order.
_JS_LOCKFILES = (
    ("bun.lock", "bun"),
    ("bun.lockb", "bun"),
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn"),
    ("package-lock.json", "npm"),
)
_JS_MANAGERS = frozenset({"npm", "pnpm", "yarn", "bun"})


async def detect_commands(workspace_path: Path, repo: Path) -> list[list[str]]:
    """Best-effort defaults from the markers at the project root, one check per toolchain.

    Only bare tool names are returned (resolved later on PATH by :func:`_resolve_argv`),
    except the Python interpreter from :func:`project_python`. Project-local launchers
    (``gradlew``, ``mvnw``, ``node_modules/.bin``) are never used: they ship with the
    repository, so the repository would choose what executes.
    """
    root = workspace_path
    commands: list[list[str]] = []
    if any(
        (root / name).exists() for name in ("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini")
    ):
        python = await project_python(repo)
        commands.append([str(python), "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"])
    if any((root / name).is_file() for name in ("deno.json", "deno.jsonc")):
        commands.append(["deno", "test"])
    elif (js := _js_command(root)) is not None:
        commands.append(js)
    if (root / "Cargo.toml").is_file():
        commands.append(["cargo", "test"])
    if (root / "go.mod").is_file():
        commands.append(["go", "test", "./..."])
    if _has_dotnet_project(root):
        commands.append(["dotnet", "test"])  # finds the single solution/project itself
    maven = (root / "pom.xml").is_file()  # Maven wins over Gradle
    gradle = not maven and any(
        (root / name).is_file()
        for name in ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
    )
    if maven and _runs_natively("mvn"):
        commands.append(["mvn", "-B", "test"])
    if gradle and _runs_natively("gradle"):
        commands.append(["gradle", "test"])
    return commands


def _runs_natively(tool: str) -> bool:
    """Maven and Gradle ship only ``.cmd``/``.bat`` launchers on Windows, which
    ``run_process`` refuses: autodetect them only when a real executable is on PATH,
    so the check is skipped (with a hint to set ``[verify] commands``) instead of
    failing on every run (audit R12)."""
    if sys.platform != "win32":
        return True
    found = which_on_path(tool)
    return found is not None and found.suffix.lower() == ".exe"


def _js_command(root: Path) -> list[str] | None:
    """``<manager> test`` when ``package.json`` defines a real ``test`` script."""
    try:
        manifest = json.loads((root / "package.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    scripts = manifest.get("scripts")
    test = scripts.get("test") if isinstance(scripts, dict) else None
    if not isinstance(test, str) or not test.strip() or "no test specified" in test:
        return None  # absent, or the placeholder that `npm init` writes
    manager = next((tool for lock, tool in _JS_LOCKFILES if (root / lock).is_file()), None)
    if manager is None:
        declared = manifest.get("packageManager")
        name = declared.split("@", 1)[0] if isinstance(declared, str) else ""
        manager = name if name in _JS_MANAGERS else "npm"
    # `bun test` is Bun's own test runner; the package's script needs `bun run test`.
    return ["bun", "run", "test"] if manager == "bun" else [manager, "test"]


def _has_dotnet_project(root: Path) -> bool:
    suffixes = {".sln", ".slnx", ".csproj", ".fsproj", ".vbproj"}
    try:
        return any(entry.is_file() and entry.suffix.lower() in suffixes for entry in root.iterdir())
    except OSError:
        return False


async def project_python(repo: Path) -> Path:
    """The repository's ``.venv`` interpreter — only if that venv is the user's own.

    A ``.venv`` tracked by git ships with the repository: running its binary would let
    the repository choose what executes, so ai-orchestra's own interpreter is used then.
    """
    for candidate in (repo / ".venv" / "Scripts" / "python.exe", repo / ".venv" / "bin" / "python"):
        if candidate.is_file():
            # Case-insensitive (".VENV" is ".venv" on Windows) and fail-closed: any git
            # error counts as "shipped by the repository".
            listed = await git(repo, "ls-files", "-z", "--", ":(icase).venv")
            trusted = listed.ok and not listed.stdout.strip(b"\0")
            return candidate if trusted else Path(sys.executable)
    return Path(sys.executable)


def which_on_path(name: str, environ: dict[str, str] | None = None) -> Path | None:
    """``shutil.which`` without the Windows quirk of searching the current directory first
    (it does so even with an explicit ``path``): only absolute PATH entries are used."""
    env = os.environ if environ is None else environ
    if Path(name).name != name:
        return None  # no relative paths like ./tool or sub/tool
    suffixes = [""]
    if sys.platform == "win32" and not Path(name).suffix:
        suffixes = [ext.lower() for ext in env.get("PATHEXT", ".EXE").split(";") if ext]
    for entry in env.get("PATH", "").split(os.pathsep):
        directory = Path(entry.strip().strip('"'))
        if not entry.strip() or not directory.is_absolute():
            continue
        for suffix in suffixes:
            candidate = directory / f"{name}{suffix}"
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
    return None


#: npm-installed launchers on Windows are ``.cmd`` scripts, which ``run_process`` refuses
#: (they run through cmd.exe). The same tool runs as ``node.exe`` plus the package's
#: JavaScript entry point, found next to the shim.
_NODE_ENTRY_POINTS: dict[str, tuple[str, ...]] = {
    "npm": ("node_modules", "npm", "bin", "npm-cli.js"),
    "pnpm": ("node_modules", "pnpm", "bin", "pnpm.cjs"),
    "yarn": ("node_modules", "yarn", "bin", "yarn.js"),
}


def _resolve_argv(
    command: Sequence[str],
    forbidden_roots: Sequence[Path],
    *,
    environ: dict[str, str] | None = None,
    windows: bool = sys.platform == "win32",
) -> tuple[str, ...]:
    """Absolute path of the program.

    Bare names are searched on PATH only — never in the current or the repository's
    directory (Windows would otherwise prefer a planted ``python.exe``) — and a hit inside
    the repository or worktree is refused. Absolute paths come from the user's config or
    from :func:`project_python`, which already checked that a ``.venv`` is the user's own.
    """
    if not command:
        raise OrchestraError("empty verification command")
    head = Path(command[0])
    if head.is_absolute():
        return (str(head), *command[1:])
    found = which_on_path(command[0], environ)
    if found is None:
        raise OrchestraError(f"verification command not found on PATH: {command[0]!r}")
    _refuse_inside(found, forbidden_roots)
    if windows and found.suffix.lower() != ".exe":
        return _node_script_argv(command, found, forbidden_roots, environ)
    return (str(found), *command[1:])


def _refuse_inside(path: Path, forbidden_roots: Sequence[Path]) -> None:
    resolved = path.resolve()
    for root in forbidden_roots:
        if resolved.is_relative_to(root.resolve()):
            raise OrchestraError(f"refusing to run {resolved}: it lives inside the repository")


def _node_script_argv(
    command: Sequence[str],
    shim: Path,
    forbidden_roots: Sequence[Path],
    environ: dict[str, str] | None,
) -> tuple[str, ...]:
    """``npm.cmd test`` → ``node.exe …/npm-cli.js test``; other scripts are refused."""
    entry = _NODE_ENTRY_POINTS.get(shim.stem.lower())
    script = shim.parent.joinpath(*entry) if entry else None
    # Like npm.cmd itself: a node.exe next to the shim first, then the one on PATH.
    beside = shim.parent / "node.exe"
    node = beside if beside.is_file() else which_on_path("node", environ)
    if script is None or not script.is_file() or node is None or node.suffix.lower() != ".exe":
        raise OrchestraError(
            f"{shim.name} is a script that Windows runs through cmd.exe, and ai-orchestra "
            "launches native programs only; set [verify] commands in your user config to a "
            "native program (an absolute path to its .exe)"
        )
    _refuse_inside(node, forbidden_roots)
    _refuse_inside(script, forbidden_roots)
    return (str(node), str(script), *command[1:])


async def verify(
    workspace_path: Path,
    commands: Sequence[Sequence[str]],
    *,
    timeout_s: float,
    forbidden_roots: Sequence[Path] = (),
) -> VerifyResult:
    """Run each command in the worktree; stop at the first failure.

    ``PYTHONPATH`` puts the worktree (and its ``src``) first, so an editable install of
    the original checkout cannot make the old code pass the tests.
    """
    if not commands:
        return VerifyResult(True, "(no verification commands configured or detected)", ())
    with tempfile.TemporaryDirectory(prefix="orchestra-pyc-") as pycache:
        # A fresh bytecode cache per check: an agent can rewrite a file within the same
        # second at the same size, and Python would then run the stale .pyc (seen in CI).
        # Agent-written code runs here: no proxy logins (official CLIs keep theirs).
        env = strip_proxy_credentials(
            build_child_env(
                extra={
                    "PYTHONPATH": f"{workspace_path / 'src'}{_pathsep()}{workspace_path}",
                    "PYTHONPYCACHEPREFIX": pycache,
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
                passthrough=TOOLCHAIN_VARS,
            )
        )
        return await _run_checks(workspace_path, commands, env, timeout_s, forbidden_roots)


def _is_pytest(command: Sequence[str]) -> bool:
    return any(Path(part).stem.lower() in ("pytest", "unittest") for part in command)


def ran_no_tests(command: Sequence[str], returncode: int | None, output: str) -> bool:
    """Whether a check ended normally without running any test.

    pytest and unittest say so with exit code 5, which is a failure for any other
    program; they exit with 0 when every test was skipped. ``go test``, ``cargo test`` and
    Maven succeed without tests, so their output decides. Other tools are trusted: exit
    code 0 counts as a passed check."""
    if returncode == 5:
        return _is_pytest(command)
    return returncode == 0 and _nothing_tested(command, output)


def _nothing_tested(command: Sequence[str], output: str) -> bool:
    tool = Path(command[0]).stem.lower()
    if tool == "go":
        lines = output.splitlines()
        tested = any(x.startswith("ok") and "[no tests to run]" not in x for x in lines)
        return not tested and ("[no test files]" in output or "[no tests to run]" in output)
    if tool == "mvn":
        return "No tests to run" in output and not re.search(r"Tests run: [1-9]", output)
    if _is_pytest(command) and _all_skipped(output):
        return True
    if tool == "cargo":
        counts = re.findall(r"^running (\d+) tests?$", output, re.MULTILINE)
        return bool(counts) and all(count == "0" for count in counts)
    return "no tests ran" in output


def _all_skipped(output: str) -> bool:
    """The last summary of pytest or unittest names skipped tests and none that ran."""
    if ran := re.findall(r"^Ran (\d+) tests? in ", output, re.MULTILINE):  # unittest
        skipped = re.findall(r"^OK \(.*?skipped=(\d+)", output, re.MULTILINE)
        return int(ran[-1]) <= (int(skipped[-1]) if skipped else 0)
    summary = re.findall(r"^.*\b\d+ [a-z]+.* in \d+\.\d+s.*$", output, re.MULTILINE)
    return bool(summary) and not re.search(r"\d+ (passed|xfailed|xpassed)", summary[-1])


#: File names each runner collects by default.
_TEST_FILES = {
    "pytest": (":(glob)**/test_*.py", ":(glob)**/*_test.py"),
    "unittest": (":(glob)**/test*.py",),
}


async def tests_vanished(workspace: Workspace, result: VerifyResult) -> bool:
    """pytest or unittest found nothing to run although the project had test files before the run:
    the change removed or broke them, which is not the same as a project without tests."""
    words = {Path(part).stem.lower() for command in result.uncollected for part in command.split()}
    files = [spec for runner, specs in _TEST_FILES.items() if runner in words for spec in specs]
    if not files:
        return False
    # `ls-tree` knows no glob pathspecs; `grep -l ""` lists the non-empty matching files
    found = await git(workspace.repo, "grep", "-l", "-e", "", workspace.base, "--", *files)
    if found.returncode not in (0, 1):  # fail closed: a check that cannot tell
        raise OrchestraError(f"git grep failed: {found.stderr_text.strip()}")
    return found.returncode == 0


async def _run_checks(
    workspace_path: Path,
    commands: Sequence[Sequence[str]],
    env: dict[str, str],
    timeout_s: float,
    forbidden_roots: Sequence[Path],
) -> VerifyResult:
    log_parts: list[str] = []
    shown: list[str] = []
    empty: list[str] = []
    uncollected: list[str] = []
    for command in commands:
        argv = _resolve_argv(command, forbidden_roots)
        shown.append(" ".join(command))
        result = await run_process(
            ProcessSpec(argv=argv, env=env, cwd=workspace_path, timeout_s=timeout_s)
        )
        log_parts.append(f"$ {' '.join(command)}\n{result.stdout_text}{result.stderr_text}")
        output = result.stdout_text + result.stderr_text
        if not result.killed and ran_no_tests(command, result.returncode, output):
            # says nothing about the code, so the next command still has its turn
            empty.append(shown[-1])
            if result.returncode == 5:
                uncollected.append(shown[-1])
        elif not result.ok:
            status = "timed out" if result.killed else f"exit {result.returncode}"
            log_parts.append(f"[{status}]")
            log = _tail("\n".join(log_parts))
            code = result.returncode
            return VerifyResult(
                False, log, tuple(shown), code, tuple(empty), uncollected=tuple(uncollected)
            )
    log = _tail("\n".join(log_parts))
    nothing = len(empty) == len(shown) and bool(uncollected)
    return VerifyResult(
        not nothing,
        log,
        tuple(shown),
        5 if nothing else None,
        tuple(empty),
        uncollected=tuple(uncollected),
    )


def _pathsep() -> str:
    return ";" if sys.platform == "win32" else ":"


def _tail(text: str) -> str:
    return text if len(text) <= MAX_LOG_CHARS else "…(truncated)…\n" + text[-MAX_LOG_CHARS:]
