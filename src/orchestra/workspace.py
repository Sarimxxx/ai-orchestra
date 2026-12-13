"""Isolated workspaces for runs that change code, and verification commands.

Every writing run works in its own ``git worktree`` on a fresh branch
``orchestra/<run-id>-<slug>`` created from ``HEAD``. The user's working tree is never
touched; only the controller commits, and only inside the run's worktree. The user
reviews and merges the branch themselves.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from orchestra.core.env import build_child_env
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
    await _git_ok(repo, "worktree", "add", "-b", branch, str(path), base)
    return Workspace(repo, path, branch, base)


async def has_uncommitted_changes(repo: Path) -> bool:
    return bool(await _git_ok(repo, "status", "--porcelain"))


async def _stage(workspace: Workspace) -> None:
    await _git_ok(workspace.path, "add", "-A", "--", ".", *JUNK_PATHSPECS)


async def workspace_diff(workspace: Workspace) -> str:
    await _stage(workspace)
    return await _git_ok(
        workspace.path, "diff", "--cached", "--no-color", "--no-ext-diff", workspace.base
    )


async def commit(workspace: Workspace, message: str) -> str | None:
    """Commit the worktree's changes; ``None`` if there was nothing to commit."""
    await _stage(workspace)
    if not await _git_ok(workspace.path, "diff", "--cached", "--name-only"):
        return None
    await _git_ok(workspace.path, "commit", "-q", "-m", message)
    return await _git_ok(workspace.path, "rev-parse", "--short", "HEAD")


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

    @property
    def skipped(self) -> bool:
        return not self.commands

    @property
    def no_tests(self) -> bool:
        """pytest exit 5 / "no tests ran": a failure that proves nothing."""
        return self.returncode == 5 or "no tests ran" in self.log


async def detect_commands(workspace_path: Path, repo: Path) -> list[list[str]]:
    """Best-effort default: pytest for Python projects (with the user's local venv)."""
    if any(
        (workspace_path / name).exists()
        for name in ("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini")
    ):
        python = await project_python(repo)
        return [[str(python), "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"]]
    return []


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


def _resolve_argv(command: Sequence[str], forbidden_roots: Sequence[Path]) -> tuple[str, ...]:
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
    found = which_on_path(command[0])
    if found is None:
        raise OrchestraError(f"verification command not found on PATH: {command[0]!r}")
    resolved = Path(found).resolve()
    for root in forbidden_roots:
        if resolved.is_relative_to(root.resolve()):
            raise OrchestraError(f"refusing to run {resolved}: it lives inside the repository")
    return (str(found), *command[1:])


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
        env = build_child_env(
            extra={
                "PYTHONPATH": f"{workspace_path / 'src'}{_pathsep()}{workspace_path}",
                "PYTHONPYCACHEPREFIX": pycache,
                "PYTHONDONTWRITEBYTECODE": "1",
            }
        )
        return await _run_checks(workspace_path, commands, env, timeout_s, forbidden_roots)


async def _run_checks(
    workspace_path: Path,
    commands: Sequence[Sequence[str]],
    env: dict[str, str],
    timeout_s: float,
    forbidden_roots: Sequence[Path],
) -> VerifyResult:
    log_parts: list[str] = []
    shown: list[str] = []
    for command in commands:
        argv = _resolve_argv(command, forbidden_roots)
        shown.append(" ".join(command))
        result = await run_process(
            ProcessSpec(argv=argv, env=env, cwd=workspace_path, timeout_s=timeout_s)
        )
        log_parts.append(f"$ {' '.join(command)}\n{result.stdout_text}{result.stderr_text}")
        if not result.ok:
            status = "timed out" if result.killed else f"exit {result.returncode}"
            log_parts.append(f"[{status}]")
            return VerifyResult(False, _tail("\n".join(log_parts)), tuple(shown), result.returncode)
    return VerifyResult(True, _tail("\n".join(log_parts)), tuple(shown))


def _pathsep() -> str:
    return ";" if sys.platform == "win32" else ":"


def _tail(text: str) -> str:
    return text if len(text) <= MAX_LOG_CHARS else "…(truncated)…\n" + text[-MAX_LOG_CHARS:]
