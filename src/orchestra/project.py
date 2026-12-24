"""The user's profile of a project (``[projects."E:/work/shop"]``) applied to a worktree.

A new worktree has only what git records: no ``node_modules``, no ``.env``. Without them the
checks of many projects fail, whatever the agent did. The profile says what to copy from the
user's checkout and what to run first. It lives in the user's config: a repository cannot
choose commands or have files copied to where agents read them.
"""

from __future__ import annotations

import filecmp
import json
import os
import re
import shutil
from collections.abc import Iterable, Sequence
from pathlib import Path, PurePosixPath

from orchestra.checks import Check
from orchestra.core.config import ProjectCommand, Settings
from orchestra.core.errors import OrchestraError
from orchestra.guard import visible
from orchestra.workspace import Workspace, detect_commands, git, refuse_links

#: What the setup installs from: after a change of one of these it runs again.
_MANIFEST = re.compile(
    r"package\.json|package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|yarn\.lock"
    r"|bun\.lockb?|pyproject\.toml|(uv|poetry|pdm)\.lock|pipfile(\.lock)?|setup\.(py|cfg)"
    r"|[\w.-]*requirements[\w.-]*\.(txt|in)|gemfile(\.lock)?|composer\.(json|lock)"
)
#: Lockfile, and how its package manager installs exactly what it says.
_INSTALL = (
    ("bun.lock", ["bun", "install", "--frozen-lockfile"]),
    ("bun.lockb", ["bun", "install", "--frozen-lockfile"]),
    ("pnpm-lock.yaml", ["pnpm", "install", "--frozen-lockfile"]),
    ("yarn.lock", ["yarn", "install", "--frozen-lockfile"]),
    ("package-lock.json", ["npm", "ci"]),
)
_LOCAL_FILE = re.compile(r"\.env(\.[\w-]+)*|[\w-]+\.local\.(json|toml|ya?ml)|local\.settings\.json")
_SAMPLE = re.compile(r".*\.(example|sample|template|dist)")
#: How many folders deep a check of a monorepo is looked for.
_DEPTH = 3


def checks(commands: Iterable[ProjectCommand]) -> list[Check]:
    return [Check(command.run, command.cwd) for command in commands]


def configured(settings: Settings, repo: Path) -> list[Check]:
    """The checks that the user named: for this project, else for all of them."""
    own = checks(settings.project(repo).commands)
    return own or [Check.of(command) for command in settings.verify.commands]


async def find_checks(settings: Settings, worktree: Path, repo: Path) -> list[Check]:
    """The user's checks, else what the files of ``worktree`` suggest."""
    found = configured(settings, repo)
    return found or [Check.of(command) for command in await detect_commands(worktree, repo)]


def is_manifest(path: str) -> bool:
    return _MANIFEST.fullmatch(path.rsplit("/", 1)[-1].casefold()) is not None


async def check_files(repo: Path, names: Sequence[str]) -> None:
    """Stop if a file cannot be copied. One that git records is in every worktree already, and
    the copy would look like a change that nobody made. A link may lead anywhere."""
    if not names:
        return
    listed = await git(repo, "--literal-pathspecs", "ls-files", "-z", "--", *names)
    if not listed.ok:
        raise OrchestraError(f"git ls-files failed: {listed.stderr_text.strip()}")
    if found := [name for name in listed.stdout_text.split("\0") if name]:
        raise OrchestraError(
            f"[projects] copy: git records {visible(found[0])}, so every worktree has it; "
            "take it out of the list"
        )
    for name in names:
        _source(repo, name)


def _source(repo: Path, name: str) -> Path:
    source = repo / name
    refuse_links(repo, [name])
    if _is_link(source):
        raise OrchestraError(f"[projects] copy: {source} is a link; name the file itself")
    if not source.exists():
        raise OrchestraError(f"[projects] copy: {source} does not exist")
    return source


def bring(workspace: Workspace, names: Sequence[str], target: Path) -> None:
    """Copy files that git does not record from the user's checkout into ``target``."""
    for name in names:
        source, place = _source(workspace.repo, name), target / name
        refuse_links(target, [name])
        place.parent.mkdir(parents=True, exist_ok=True)
        _copy(source, place)


def _copy(source: Path, place: Path) -> None:
    """Copy a file, or a folder with everything in it but links: these would lead the agents
    out of the worktree. A link in ``place`` could lead back to ``source``, even to its loss."""
    if _is_link(place):
        raise OrchestraError(f"{place} is a link; stopped")
    if not source.is_dir():
        _copy_private(source, place)
        return
    place.mkdir(exist_ok=True)
    for entry in sorted(source.iterdir()):
        if not _is_link(entry):
            _copy(entry, place / entry.name)


def _copy_private(source: Path, place: Path) -> None:
    """Copy one file so that only its owner can read it, from the first byte on: a ``.env`` must
    not be open to other users of the machine while the worktree exists."""
    place.unlink(missing_ok=True)  # an earlier try; O_EXCL then follows no link put there since
    mode = 0o600 | (source.stat().st_mode & 0o100)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with source.open("rb") as content, os.fdopen(os.open(place, flags, mode), "wb") as copy:
        shutil.copyfileobj(content, copy)


def _is_link(path: Path) -> bool:
    """A symlink, or a Windows junction, which is no symlink for Python."""
    if path.is_symlink():
        return True
    real, plain = path.resolve(), path.parent.resolve() / path.name
    return os.path.normcase(real) != os.path.normcase(plain)


def untouched(workspace: Workspace, name: str) -> bool:
    """Whether a file that git does not record is still the copy the run started with."""
    source, copy = workspace.repo / name, workspace.path / name
    if name not in workspace.private:
        return False
    try:
        return source.is_file() and copy.is_file() and filecmp.cmp(source, copy, shallow=False)
    except OSError:
        return False


# ------------------------------------------------------- `orchestra init --project`
async def suggest(repo: Path) -> str:
    """A ``[projects]`` table to start from. It is only shown: the user decides what runs."""
    folders = await _folders(repo)
    commands: list[Check] = []
    setup: list[Check] = []
    for place in folders:
        root = repo / place
        for argv in await detect_commands(root, root if (root / ".venv").is_dir() else repo):
            # a check further up of the same kind covers the folders below it
            if not any(_kind(x.argv) == _kind(argv) and _covers(x.cwd, place) for x in commands):
                commands.append(Check(tuple(argv), place))
        install = next((run for lock, run in _INSTALL if (root / lock).is_file()), None)
        if install:
            setup.append(Check(tuple(install), place))
    listed = await git(repo, "ls-files", "--others", "--ignored", "--exclude-standard", "-z")
    local = [
        name
        for name in listed.stdout_text.split("\0")
        if _LOCAL_FILE.fullmatch(PurePosixPath(name).name)
        and not _SAMPLE.fullmatch(name)
        and "node_modules" not in PurePosixPath(name).parts
    ]
    lines = [f"[projects.{json.dumps(repo.as_posix(), ensure_ascii=False)}]"]
    lines += _table("commands", commands) or ['# commands = [["npm", "test"]]']
    lines += _table("setup", setup)
    if local:
        lines.append(
            f"copy = {json.dumps(sorted(local), ensure_ascii=False)}  # agents can read them"
        )
    lines.append('# protect = ["tools/check.js"]  # part of the checks, but only a script names it')
    return "\n".join(lines) + "\n"


def _kind(argv: Sequence[str]) -> str:
    return "pytest" if "pytest" in argv else argv[0]


def _covers(top: str, folder: str) -> bool:
    return not top or folder == top or folder.startswith(f"{top}/")


async def _folders(repo: Path) -> list[str]:
    """The folders with files in git, the root first, then from the top down."""
    listed = await git(repo, "ls-files", "-z")
    if not listed.ok:
        raise OrchestraError(f"git ls-files failed: {listed.stderr_text.strip()}")
    parents = {PurePosixPath(name).parent for name in listed.stdout_text.split("\0") if name}
    found = {p for parent in parents for p in (parent, *parent.parents) if len(p.parts) <= _DEPTH}
    found.add(PurePosixPath("."))
    ordered = sorted(found, key=lambda p: (len(p.parts), p))
    return ["" if p == PurePosixPath(".") else str(p) for p in ordered]


def _table(key: str, found: Sequence[Check]) -> list[str]:
    if not found:
        return []
    rows = []
    for check in found:
        run = json.dumps(list(check.argv), ensure_ascii=False)
        cwd = json.dumps(check.cwd, ensure_ascii=False)
        rows.append(f"  {{ run = {run}, cwd = {cwd} }}," if check.cwd else f"  {run},")
    return [f"{key} = [", *rows, "]"]
