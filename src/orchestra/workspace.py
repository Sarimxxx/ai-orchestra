"""Isolated workspaces for runs that change code, and verification commands.

Every writing run works in its own ``git worktree`` on a fresh branch
``orchestra/<run-id>-<slug>`` created from ``HEAD``. The user's working tree is never
touched; only the controller commits, and only inside the run's worktree. The user
reviews and merges the branch themselves.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from orchestra import pytest_run
from orchestra.checks import Check, Failure
from orchestra.core.env import build_child_env, strip_proxy_credentials
from orchestra.core.errors import DiffTooLargeError, OrchestraError
from orchestra.core.process import (
    DEFAULT_MAX_OUTPUT_BYTES,
    ProcessResult,
    ProcessSpec,
    run_process,
)
from orchestra.core.resolve import resolve_executable
from orchestra.core.scratch import rmtree
from orchestra.guard import Change, mask, visible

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
#: The hooks that ``git add`` and ``git commit`` can fire.
_HOOK_EVENTS = (
    "pre-commit",
    "prepare-commit-msg",
    "commit-msg",
    "post-commit",
    "post-index-change",
    "post-checkout",
    "reference-transaction",
)
#: A diff in one known form, whatever the user's git config says about prefixes.
DIFF_OPTIONS = ("--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")
#: What the guard reads: one file at most, and all files together.
READ_LIMIT = 5 * 1024 * 1024
READ_TOTAL = 100 * 1024 * 1024
_SUBMODULE = "160000"
_COPY_ID = re.compile(r"[0-9a-f]{8}")


async def git(
    cwd: Path,
    *args: str,
    timeout_s: float = 120.0,
    stdin: bytes | None = None,
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
    env: Mapping[str, str] | None = None,
) -> ProcessResult:
    """Run git; ``env`` adds variables for this call."""
    exe = resolve_executable("git")
    spec = ProcessSpec(
        argv=exe.argv(*args),
        env=build_child_env(extra=env),
        cwd=cwd,
        timeout_s=timeout_s,
        stdin=stdin,
        max_output_bytes=max_output_bytes,
    )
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
    #: Where ``path`` led when the worktree was made. A junction put in its place later, say
    #: to the user's own checkout, must not be followed.
    real: Path | None = None
    #: Files copied from the user's checkout (``.env``): never part of a diff or a commit,
    #: whatever becomes of ``.gitignore``.
    private: tuple[str, ...] = ()


def refuse_moved(workspace: Workspace) -> None:
    """Stop if the worktree's folder is not the one the run created."""
    if workspace.real is not None and workspace.path.resolve() != workspace.real:
        raise OrchestraError(f"the worktree {workspace.path} was replaced; stopped")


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


@contextlib.contextmanager
def no_hooks() -> Iterator[list[str]]:
    """Options for a git command that must start no program: hooks and fsmonitor off.

    git reads an empty ``core.hooksPath`` as the root folder, so the path is a new empty
    folder. Hooks defined in the config (git 2.54+) ignore that path and are switched off
    per event."""
    with tempfile.TemporaryDirectory(prefix="orchestra-nohooks-") as empty:
        options = ["core.fsmonitor=false", f"core.hooksPath={empty}"]
        options += [f"hook.{event}.enabled=false" for event in _HOOK_EVENTS]
        yield [part for option in options for part in ("-c", option)]


async def _wt_run(
    workspace: Workspace,
    *args: str,
    stdin: bytes | None = None,
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
    env: Mapping[str, str] | None = None,
) -> ProcessResult:
    """git in the worktree with its admin dir pinned, fsmonitor off and no git hooks.

    Hooks would run code the agent may have written: ``core.hooksPath`` is often relative
    (husky), so it names a folder in the worktree, and ``post-index-change`` fires on a
    plain ``git add``, before anybody was asked."""
    refuse_moved(workspace)
    gitdir = workspace.gitdir or await worktree_gitdir(workspace.repo, workspace.path)
    with no_hooks() as options:
        pinned = [f"--git-dir={gitdir}", f"--work-tree={workspace.path}"]
        result = await git(
            workspace.path,
            *pinned,
            *options,
            *args,
            stdin=stdin,
            max_output_bytes=max_output_bytes,
            env=env,
        )
    if not result.ok:
        raise OrchestraError(f"git {' '.join(args[:2])} failed: {result.stderr_text.strip()}")
    return result


async def _wt_git(workspace: Workspace, *args: str) -> str:
    return (await _wt_run(workspace, *args)).stdout_text.strip()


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
    await _add_worktree(repo, "-b", branch, str(path), base)
    return Workspace(repo, path, branch, base, await worktree_gitdir(repo, path), path.resolve())


async def _add_worktree(repo: Path, *args: str) -> None:
    for attempt in range(_LOCK_RETRIES + 1):
        with no_hooks() as options:  # post-checkout
            added = await git(repo, *options, "worktree", "add", *args)
        if added.ok:
            return
        # another orchestra process on this repository holds a git lock (audit R13)
        if attempt == _LOCK_RETRIES or ".lock" not in added.stderr_text:
            raise OrchestraError(f"git worktree add failed: {added.stderr_text.strip()}")
        await asyncio.sleep(0.5 * (attempt + 1))


async def has_uncommitted_changes(repo: Path) -> bool:
    quiet = ("--no-optional-locks", "-c", "core.fsmonitor=false")
    return bool(await _git_ok(repo, *quiet, "status", "--porcelain"))


async def _stage(workspace: Workspace) -> None:
    private = [spec for path in workspace.private for spec in _leave_out(path)]
    await _wt_git(workspace, "add", "-A", "--", ".", *JUNK_PATHSPECS, *private)
    if workspace.private:  # an agent or a setup may have added one by itself
        options = ("-r", "-f", "-q", "--cached", "--ignore-unmatch")
        await _wt_git(workspace, "--literal-pathspecs", "rm", *options, "--", *workspace.private)


def _leave_out(path: str) -> tuple[str, str]:
    """Pathspecs for a file, or a folder with everything in it. The last character is a
    pattern (``.en[v]``): git refuses to add anything if a plain name is ignored anyway."""
    plain = re.sub(r"([*?\[\\])", r"\\\1", path[:-1])
    last = path[-1]
    last = f"[{last}]" if last.isascii() and last.isalnum() else "?" * len(last.encode())
    return f":(exclude,top,glob){plain}{last}", f":(exclude,top,glob){plain}{last}/**"


async def workspace_diff(workspace: Workspace, *, whole: bool = False) -> str:
    """The run's change as text; ``whole`` refuses one that was cut at the output limit."""
    await _stage(workspace)
    found = await _wt_run(workspace, "diff", "--cached", *DIFF_OPTIONS, workspace.base)
    if whole and found.truncated:
        raise DiffTooLargeError("the diff is too large to read")
    return found.stdout_text.strip()


async def user_diff(cwd: Path, *span: str) -> str:
    """``git diff <span>`` for the whole repository around ``cwd``."""
    root = await repo_root(cwd)
    return await _user_diff(root, span)


async def uncommitted_diff(cwd: Path) -> str:
    """Everything in the user's working tree that ``HEAD`` does not have, new files too.

    ``git diff HEAD`` leaves out files git does not track yet. They are marked as "to be
    added" in a copy of the index: the user's own index stays as it is, and the content of
    these files is not stored in the repository. Ignored files and build by-products stay out."""
    root = await repo_root(cwd)
    index = Path(await _git_ok(root, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    with tempfile.TemporaryDirectory(prefix="orchestra-index-") as folder, no_hooks() as options:
        copy = Path(folder) / "index"
        if index.is_file():
            shutil.copyfile(index, copy)
        env = {"GIT_INDEX_FILE": str(copy)}
        options += ["-c", "core.splitIndex=false"]
        listed = await git(
            root,
            *options,
            *("ls-files", "--others", "--exclude-standard", "-z", "--", ".", *JUNK_PATHSPECS),
            env=env,
        )
        if not listed.ok or listed.truncated:
            why = listed.stderr_text.strip() or "too many new files"
            raise OrchestraError(f"git ls-files failed: {why}")
        # a name that ends with "/" is another git repository: its files are not ours
        new = [name for name in listed.stdout.split(b"\0") if name and not name.endswith(b"/")]
        if new:
            added = await git(
                root,
                "--literal-pathspecs",
                *options,
                *("add", "--intent-to-add", "--pathspec-from-file=-", "--pathspec-file-nul"),
                stdin=b"\0".join(new),
                env=env,
            )
            if not added.ok:
                raise OrchestraError(f"git add failed: {added.stderr_text.strip()}")
        return await _user_diff(root, ("HEAD",), env)


async def _user_diff(root: Path, span: Sequence[str], env: Mapping[str, str] | None = None) -> str:
    found = await git(root, "-c", "core.quotePath=false", "diff", *DIFF_OPTIONS, *span, env=env)
    if not found.ok:
        raise OrchestraError(f"git diff failed: {found.stderr_text.strip()}")
    if found.truncated:
        raise DiffTooLargeError("the diff is too large to read; review a narrower range")
    return found.stdout_text


async def workspace_tree(workspace: Workspace) -> str:
    """The git tree id of the worktree's content, as :func:`commit` would record it."""
    await _stage(workspace)
    return await _wt_git(workspace, "write-tree")


async def head_commit(workspace: Workspace) -> tuple[str, str]:
    """Full ids of the worktree's last commit and of its tree."""
    commit_id, tree = (await _wt_git(workspace, "rev-parse", "HEAD", "HEAD^{tree}")).split()
    return commit_id, tree


async def tree_changes(workspace: Workspace, tree: str) -> list[Change]:
    """Every file that differs between the run's base and ``tree``, with its content.

    Straight from git's objects: neither the agent's ``.gitattributes`` nor the user's diff
    settings can hide a file or change its text."""
    listed = await _wt_run(
        workspace, "diff-tree", "-r", "-z", "--raw", "--no-renames", workspace.base, tree
    )
    if listed.truncated:  # fail closed: a list cut short would look like a small change
        raise OrchestraError("the change touches too many files to check")
    fields = listed.stdout_text.split("\0")
    entries = [
        (*meta.lstrip(":").split()[:4], path)
        for meta, path in zip(fields[::2], fields[1::2], strict=False)
    ]
    # before the content goes to a critic or a commit: is it the worktree's own?
    refuse_links(workspace.path, [path for *_, new, path in entries if new.strip("0")])
    blobs = [
        blob
        for old_mode, new_mode, old, new, _ in entries
        for mode, blob in ((old_mode, old), (new_mode, new))
        if mode != _SUBMODULE and blob.strip("0")
    ]
    sizes = await _blob_sizes(workspace, blobs)
    contents = await _read_blobs(workspace, sizes)
    changes = []
    for _, new_mode, old, new, path in entries:
        before = contents.get(old, b"")
        if not new.strip("0"):
            changes.append(Change(path, before))
        elif new_mode == _SUBMODULE:
            changes.append(Change(path, before, unread="a nested git repository"))
        elif new in contents:
            changes.append(Change(path, before, contents[new], sizes[new]))
        else:
            size = f"{sizes[new] / (1024 * 1024):.1f} MB"
            changes.append(Change(path, before, None, sizes[new], f"too large: {size}"))
    return changes


async def tree_entries(workspace: Workspace, tree: str) -> dict[str, str]:
    """Mode and blob of every file in ``tree``, by path."""
    listed = await _wt_run(workspace, "ls-tree", "-r", "-z", "--full-tree", tree)
    if listed.truncated:
        raise OrchestraError("the repository has too many files to list")
    pairs = [item.split("\t", 1) for item in listed.stdout_text.split("\0") if item]
    return {path: meta for meta, path in pairs}


def refuse_links(root: Path, paths: Sequence[str]) -> None:
    """Stop if a folder above one of ``paths`` leads out of the worktree. For git a Windows
    junction is an ordinary folder: it would read, overwrite and delete the files behind it."""
    root = root.resolve()
    for folder in {(root / path).parent for path in paths}:
        shown = visible(folder.relative_to(root).as_posix())
        try:
            inside = folder.resolve().is_relative_to(root)
        except (OSError, RuntimeError) as exc:  # a link to itself; RuntimeError before 3.13
            raise OrchestraError(f"the folder {shown} cannot be followed; stopped") from exc
        if not inside:
            raise OrchestraError(f"the folder {shown} leads out of the worktree; stopped")


async def link_outside(folder: Path) -> str | None:
    """A symlink that git records in ``folder`` and that leads out of it or into git's own
    folder, if there is one. An agent that is held by path rules only could write through it."""
    listed = await git(folder, "-c", "core.fsmonitor=false", "ls-files", "-s", "-z")
    if not listed.ok:
        return None  # not a repository: nobody brought links along
    if listed.truncated:
        raise OrchestraError("the repository has too many files to list")
    root = folder.resolve()
    for entry in listed.stdout_text.split("\0"):
        meta, _, name = entry.partition("\t")
        if meta.startswith("120000 ") and (folder / name).is_symlink():
            try:
                target = (folder / name).resolve().relative_to(root)
                inside = ".git" not in (part.casefold() for part in target.parts)
            except (OSError, RuntimeError, ValueError):  # outside, or a link to itself
                inside = False
            if not inside:
                return visible(name)
    return None


def _refuse_to_replace(workspace: Workspace, paths: Sequence[str]) -> None:
    """Stop unless git can write ``paths`` without emptying a folder. It would clear one that
    stands in a file's place, and everything behind a junction in it or in its place."""
    refuse_links(workspace.path, paths)
    for path in paths:
        entry = workspace.path / path
        if entry.is_dir() and not entry.is_symlink():  # git removes a symlink as such
            raise OrchestraError(
                f"a folder is in the place of the file {visible(path)}; stopped, remove it yourself"
            )


async def undo(workspace: Workspace, paths: Sequence[str]) -> None:
    """Put ``paths`` back as they were at the run's base; files it did not have go."""
    _refuse_to_replace(workspace, paths)
    if paths:
        await _wt_run(
            workspace,
            "--literal-pathspecs",
            *("restore", f"--source={workspace.base}", "--staged", "--worktree"),
            *("--pathspec-from-file=-", "--pathspec-file-nul"),
            stdin="\0".join(paths).encode(),
        )


async def put_back(workspace: Workspace, tree: str, paths: Sequence[str]) -> None:
    """Write ``paths`` again exactly as ``tree`` has them.

    An empty index of its own makes git write every file: the worktree's index is within
    the agent's reach and could claim that a changed file is unchanged. Afterwards the
    content is compared, so a file that cannot be put back stops the run."""
    if not paths:
        return
    _refuse_to_replace(workspace, paths)
    with tempfile.TemporaryDirectory(prefix="orchestra-index-") as folder:
        env = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        await _wt_run(workspace, "read-tree", tree, env=env)
        names = "".join(f"{path}\0" for path in paths).encode()
        await _wt_run(workspace, "checkout-index", "--force", "-z", "--stdin", stdin=names, env=env)
    wanted = await tree_entries(workspace, tree)
    now = await tree_entries(workspace, await workspace_tree(workspace))
    if wrong := [path for path in paths if now.get(path) != wanted.get(path)]:
        raise OrchestraError(f"cannot put back the locked test {wrong[0]}")


async def return_to(workspace: Workspace, tree: str) -> str | None:
    """Make the files that git records those of ``tree`` again. Returns the tree they were,
    which stays readable in git, or ``None`` if there was nothing to undo."""
    now = await workspace_tree(workspace)
    if now == tree:
        return None
    old, new = await tree_entries(workspace, tree), await tree_entries(workspace, now)
    _refuse_to_replace(workspace, sorted({path for path, _ in old.items() ^ new.items()}))
    await _wt_run(workspace, "read-tree", "--reset", "-u", tree)
    if await workspace_tree(workspace) != tree:
        raise OrchestraError(f"cannot undo the edits in {workspace.path} (git tree {now})")
    return now


async def mixed_tree(workspace: Workspace, tree: str, paths: Sequence[str]) -> str:
    """A tree like ``tree``, but with ``paths`` as they were before the run: files the base
    did not have are gone. Nothing in the worktree or its index changes."""
    base = await tree_entries(workspace, workspace.base)
    # removals first: a new file may stand where the base has a folder
    gone = [f"0 {'0' * len(tree)}\t{path}\0" for path in paths if path not in base]
    old = [f"{base[path]}\t{path}\0" for path in paths if path in base]
    with tempfile.TemporaryDirectory(prefix="orchestra-index-") as folder:
        env = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        await _wt_run(workspace, "read-tree", tree, env=env)
        await _wt_run(
            workspace,
            *("update-index", "--add", "--replace", "-z", "--index-info"),
            stdin="".join([*gone, *old]).encode(),
            env=env,
        )
        return (await _wt_run(workspace, "write-tree", env=env)).stdout_text.strip()


async def unrecorded(workspace: Workspace) -> list[str]:
    """What the worktree has and :func:`workspace_tree` leaves out: ignored files, build
    by-products, and tracked files that the index was told not to look at. A folder with
    nothing else in it is one entry with a final ``/``."""
    await _stage(workspace)
    listed = await _wt_run(
        workspace, "ls-files", "--others", "--directory", "--no-empty-directory", "-z"
    )
    flags = await _wt_run(workspace, "ls-files", "-v", "-z")
    if listed.truncated or flags.truncated:
        raise OrchestraError("the worktree has too many files to list")
    found = [name for name in listed.stdout_text.split("\0") if name]
    for entry in flags.stdout_text.split("\0"):
        flag, path = entry[:1], entry[2:]
        # lower case: "assume unchanged"; S: "skip". A sparse checkout sets that as well and
        # pays with a second run: a file that is gone looks the same.
        if flag.islower() or flag == "S":
            found.append(path)
    return found


async def _blob_sizes(workspace: Workspace, blobs: Sequence[str]) -> dict[str, int]:
    if not blobs:
        return {}
    wanted = "".join(f"{blob}\n" for blob in dict.fromkeys(blobs)).encode()
    found = await _wt_run(workspace, "cat-file", "--batch-check", stdin=wanted)
    sizes = {}
    for line in found.stdout_text.splitlines():
        blob, _kind, size = line.split()  # "<id> missing" fails here: a broken repository
        sizes[blob] = int(size)
    return sizes


async def _read_blobs(workspace: Workspace, sizes: dict[str, int]) -> dict[str, bytes]:
    """The contents within :data:`READ_LIMIT` and :data:`READ_TOTAL`, smallest first."""
    chosen, total = [], 0
    for blob, size in sorted(sizes.items(), key=lambda item: item[1]):
        if size > READ_LIMIT or total + size > READ_TOTAL:
            break
        chosen.append(blob)
        total += size
    if not chosen:
        return {}
    found = await _wt_run(
        workspace,
        "cat-file",
        "--batch",
        stdin="".join(f"{blob}\n" for blob in chosen).encode(),
        max_output_bytes=total + 200 * len(chosen),
    )
    contents, at = {}, 0
    for blob in chosen:  # "<id> blob <size>\n<content>\n" each
        start = found.stdout.index(b"\n", at) + 1
        at = start + sizes[blob] + 1
        contents[blob] = found.stdout[start : at - 1]
    return contents


async def hook_dirs(repo: Path) -> list[str]:
    """The folder inside the repository that ``core.hooksPath`` names, if any."""
    found = await git(repo, "config", "--type=path", "--get", "core.hooksPath")
    value = found.stdout_text.strip()
    if not value:
        return []
    path = Path(os.path.normpath(repo / value))
    root = Path(os.path.normpath(repo))
    if path == root or not path.is_relative_to(root):
        return []
    return [path.relative_to(root).as_posix()]


async def commit(
    workspace: Workspace, message: str, *, tree: str | None = None, parent: str | None = None
) -> str | None:
    """Commit the worktree's changes; ``None`` if there was nothing to commit. ``tree`` and
    ``parent`` are the content and the last commit that were agreed to: anything else is
    refused, and so is a worktree that is not on the run's branch any more."""
    on = await _wt_git(workspace, "rev-parse", "--symbolic-full-name", "HEAD")
    if on != f"refs/heads/{workspace.branch}":
        raise OrchestraError(
            f"the worktree is not on branch {workspace.branch} any more; nothing was committed"
        )
    if await workspace_tree(workspace) != tree and tree is not None:
        raise OrchestraError("the worktree changed just before the commit; nothing was committed")
    if parent is not None and (await head_commit(workspace))[0] != parent:
        raise OrchestraError("the branch moved just before the commit; nothing was committed")
    if not await _wt_git(workspace, "diff", "--cached", "--name-only"):
        return None
    await _wt_git(workspace, "commit", "-q", "-m", message)
    return await _wt_git(workspace, "rev-parse", "--short", "HEAD")


async def branch_diff(repo: Path, base: str, branch: str) -> str:
    """What ``branch`` changed since ``base`` (a finished run's committed work)."""
    return await _git_ok(repo, "diff", *DIFF_OPTIONS, base, branch, "--")


async def remove_workspace(workspace: Workspace) -> None:
    await git(workspace.repo, "worktree", "remove", "--force", str(workspace.path))


#: Copies in use: the old code may still be checked when the next copy is made.
_live_copies: set[str] = set()


@contextlib.asynccontextmanager
async def base_copy(workspace: Workspace, tree: str | None = None) -> AsyncIterator[Path]:
    """A second, clean worktree, removed afterwards: the code as it was before the run, or
    exactly the content of ``tree``."""
    stem = f"{workspace.path.name}-base-"
    await _remove_old_copies(workspace.repo, workspace.path.with_name(stem))
    # a new name: whatever else is in that folder is not ours to delete
    path = workspace.path.with_name(stem + uuid.uuid4().hex[:8])
    _live_copies.add(_same_path(path))
    try:
        await _add_worktree(workspace.repo, "--detach", str(path), workspace.base)
        if tree is not None:
            copy = replace(workspace, path=path, gitdir=None, real=None)
            await _wt_run(copy, "read-tree", "--reset", "-u", tree)
        yield path
    finally:
        await git(workspace.repo, "worktree", "remove", "--force", str(path))
        # git leaves a folder with a junction in it (made by a check) and reports success
        if path.exists():
            with contextlib.suppress(OSError):
                await asyncio.to_thread(rmtree, path)
            await git(workspace.repo, "worktree", "prune")
        _live_copies.discard(_same_path(path))


async def _remove_old_copies(repo: Path, stem: Path) -> None:
    """Copies of a killed process: worktrees of ``repo`` with a name that only
    :func:`base_copy` gives."""
    listed = await git(repo, "worktree", "list", "--porcelain")
    for line in listed.stdout_text.splitlines():
        found = line.removeprefix("worktree ")
        same = Path(found).name[:-8] == stem.name and _COPY_ID.fullmatch(found[-8:])
        if _same_path(Path(found)) in _live_copies:
            continue
        if found != line and same and _same_path(Path(found).parent) == _same_path(stem.parent):
            await git(repo, "worktree", "remove", "--force", found)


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
    #: The commands whose output shows that tests ran and passed (:func:`shows_tests`).
    tested: tuple[str, ...] = ()
    #: Modules that pytest loads as plugins (``pytest_run.Counted``).
    plugins: tuple[str, ...] = ()
    #: The code ended pytest with an exit code that claims all was well, or that there were no
    #: tests: a failure, but not one that a test found.
    cut_short: bool = False
    #: The commands that failed.
    failed: tuple[str, ...] = ()
    #: The tests that failed, as far as pytest reported them.
    failures: tuple[Failure, ...] = ()
    #: :attr:`failures` are all that went wrong: every command that failed is a pytest that
    #: came to its end.
    explained: bool = False
    #: Tests that failed once and then passed, alone and with all the others.
    flaky: tuple[str, ...] = ()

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
        # several failures at once show more than the first one, and cost one repair round
        commands.append(
            [str(python), "-m", "pytest", "-q", "--maxfail=10", "-p", "no:cacheprovider"]
        )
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
    if sys.platform == "win32":
        found = which_on_path(tool)
        return found is not None and found.suffix.lower() == ".exe"
    else:
        return True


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
    commands: Sequence[Check | Sequence[str]],
    *,
    timeout_s: float,
    forbidden_roots: Sequence[Path] = (),
    only: Sequence[str] = (),
) -> VerifyResult:
    """Run every command in the worktree, also after one that failed: a repair should see all
    that is wrong. ``only`` limits pytest to these test files (absolute paths).

    ``PYTHONPATH`` puts the worktree (and its ``src``) first, so an editable install of
    the original checkout cannot make the old code pass the tests.
    """
    if not commands:
        return VerifyResult(True, "(no verification commands configured or detected)", ())
    ran = []
    for command in map(Check.of, commands):
        run = _Runner(workspace_path, command, timeout_s, forbidden_roots)
        ran.append(await run(only) if only else await _without_flaky(run))
    return _summary(ran)


def is_pytest(command: Sequence[str]) -> bool:
    """pytest or unittest: they need no settings in the project to find tests."""
    names = (Path(part.removeprefix("-m")).stem.lower() for part in command)
    return any(name in ("pytest", "unittest") for name in names)


def shows_tests(  # noqa: PLR0911 - one return per tool
    command: Sequence[str], output: str
) -> bool | None:
    """Whether the output of a green check shows that tests ran; ``None``: this tool's output
    is not known. Exit code 0 alone says little: code that calls ``os._exit(0)`` ends pytest
    with it before the first test."""
    tool = Path(command[0]).stem.lower()
    if is_pytest(command):
        if ran := re.findall(r"^Ran (\d+) tests? in ", output, re.MULTILINE):  # unittest
            skipped = re.findall(r"^OK \(.*?skipped=(\d+)", output, re.MULTILINE)
            return int(ran[-1]) > (int(skipped[-1]) if skipped else 0)
        # with "-qq" (or "-q" here and in the project's settings) there is no summary
        dots = re.search(r"^[.sxXFE]*[.xX][.sxXFE]*(\s+\[\s*\d+%\])?$", output, re.MULTILINE)
        return bool(dots or re.search(r"\b[1-9]\d* (passed|xfailed|xpassed)\b", output))
    if tool == "go":
        lines = [x for x in output.splitlines() if x.startswith("ok") or "[no test files]" in x]
        found = any(x.startswith("ok") and "[no tests to run]" not in x for x in lines)
        return found if lines else None  # none: `go vet`
    if tool == "cargo":
        if "running " not in output and " passed" not in output:
            return None  # a test harness of the project's own
        return re.search(r"\b[1-9]\d* passed\b", output) is not None
    if tool == "mvn":
        counts = re.findall(r"Tests run: (\d+)(?:, [EF]\w+: \d+)*(?:, Skipped: (\d+))?", output)
        return any(int(ran) > int(skipped or 0) for ran, skipped in counts)
    return None


def ran_no_tests(command: Sequence[str], returncode: int | None, output: str) -> bool:
    """Whether a check ended normally without running any test.

    pytest and unittest say so with exit code 5, which is a failure for any other
    program. Otherwise they, ``go`` and ``cargo`` have to show a test that ran. Maven can be
    told to be quiet, so there only a message about no tests counts. Other tools are
    trusted: exit code 0 counts as a passed check."""
    if returncode == 5:
        return is_pytest(command)
    if returncode != 0:
        return False
    shown = shows_tests(command, output)
    if shown is None:
        return "no tests ran" in output
    if Path(command[0]).stem.lower() == "mvn" and not shown:
        return any(x in output for x in ("No tests to run", "Tests are skipped.", "Tests run: "))
    return not shown


@dataclass(frozen=True, slots=True)
class _Ran:
    """One verification command that was run once."""

    name: str
    log: str
    state: Literal["passed", "empty", "failed", "cut-short"]
    returncode: int | None
    #: The output or pytest itself shows that a test ran and passed.
    tested: bool = False
    failures: tuple[Failure, ...] = ()
    explained: bool = False
    plugins: tuple[str, ...] = ()
    flaky: tuple[str, ...] = ()
    #: Which of the watched tests passed.
    good: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class _Runner:
    """Runs one command in a worktree; for pytest also only some of its tests."""

    root: Path
    command: Check
    timeout_s: float
    forbidden_roots: Sequence[Path]

    async def __call__(self, only: Sequence[str] = (), watch: Sequence[str] = ()) -> _Ran:
        work, name = self.root / self.command.cwd, self.command.name
        if not work.resolve().is_relative_to(self.root.resolve()):
            raise OrchestraError(
                f"the folder {self.command.cwd} leads out of the worktree; stopped"
            )
        if not work.is_dir():
            return _Ran(name, f"$ {name}\n[there is no such folder]", "failed", 1)
        with tempfile.TemporaryDirectory(prefix="orchestra-pyc-") as pycache:
            # A fresh bytecode cache per check: an agent can rewrite a file within the same
            # second at the same size, and Python would then run the stale .pyc (seen in CI).
            # Agent-written code runs here: no proxy logins (official CLIs keep theirs).
            env = strip_proxy_credentials(
                build_child_env(
                    extra={
                        "PYTHONPATH": python_path(work),
                        "PYTHONPYCACHEPREFIX": pycache,
                        "PYTHONDONTWRITEBYTECODE": "1",
                    },
                    passthrough=TOOLCHAIN_VARS,
                )
            )
            argv = _resolve_argv(self.command.argv, self.forbidden_roots)
            counted = Path(pycache) / "result.json"
            wrapped = pytest_run.wraps(argv)
            if wrapped:
                roots = (*self.forbidden_roots, self.root)
                argv = pytest_run.wrap(argv, counted, roots, work, only=only, watch=watch)
            result = await run_process(
                ProcessSpec(argv=argv, env=env, cwd=work, timeout_s=self.timeout_s)
            )
            return self._outcome(result, pytest_run.read(counted) if wrapped else None, wrapped)

    def _outcome(
        self, result: ProcessResult, found: pytest_run.Counted | None, wrapped: bool
    ) -> _Ran:
        name, argv, code = self.command.name, self.command.argv, result.returncode
        log = f"$ {name}\n{result.stdout_text}{result.stderr_text}"
        if wrapped and found is None and not result.killed and code in (0, 5):
            # the code ended the process as if all was well, or as if there were no tests
            log += f"\n[pytest was ended before it could finish: exit {code} is no result]"
            return _Ran(name, log, "cut-short", 1)
        plugins = found.plugins if found else ()
        if found is not None and found.failures and code in (0, 5):
            log += f"\n[tests failed, but pytest was told to end with exit {code}]"
            code = 1
        if found is not None:
            ran = found.passed > 0
            nothing_ran = code == 5 or (code == 0 and not ran)
        else:
            output = (result.stdout_text + result.stderr_text).replace("\r\n", "\n")
            ran = bool(shows_tests(argv, output))
            nothing_ran = ran_no_tests(argv, code, output)
        if not result.killed and nothing_ran:
            return _Ran(name, log, "empty", code, plugins=plugins)
        if result.ok and code == 0:
            good = found.good if found else frozenset[str]()
            return _Ran(name, log, "passed", 0, ran, plugins=plugins, good=good)
        log += f"\n[{'timed out' if result.killed else f'exit {code}'}]"
        failures = tuple(self._failure(*item) for item in found.failures) if found else ()
        # exit code 1: tests failed and all were run; any other one is a broken session
        explained = bool(failures) and code == 1 and not (found and found.cut)
        return _Ran(name, log, "failed", code, False, failures, explained, plugins)

    def _failure(self, test: str, file: str, trace: str, whole: bool) -> Failure:
        with contextlib.suppress(ValueError, OSError):
            file = Path(file).resolve().relative_to(self.root.resolve()).as_posix()
        # a clean copy has another path: the same failure should read the same there
        for root in (str(self.root).replace("\\", "\\\\"), str(self.root), self.root.as_posix()):
            trace = trace.replace(root, ".")
        return Failure.of(test, file, mask(trace), whole=whole)


async def _without_flaky(run: _Runner) -> _Ran:
    """The result of ``run``. If a test fails, it gets one more try alone, and if that helps,
    everything runs again: only a complete green run counts, because a test that fails
    after others may well pass alone."""
    first = await run()
    if not first.explained:
        return first
    names = tuple(failure.test for failure in first.failures)
    if any("::" not in name for name in names):  # a file that cannot even be imported
        return first
    alone = await run(names, names)
    if not alone.good.issuperset(names):  # one of them failed again, or was skipped
        return first
    again = await run(watch=names)
    if again.state in ("failed", "cut-short"):
        return again
    return replace(again, flaky=names) if again.good.issuperset(names) else first


async def set_up(
    root: Path, commands: Sequence[Check], *, timeout_s: float, forbidden_roots: Sequence[Path] = ()
) -> VerifyResult | None:
    """Prepare a worktree for the checks (``npm ci``); the failure, if there is one."""
    for command in commands:
        ran = await _Runner(root, command, timeout_s, forbidden_roots)()
        if ran.state not in ("passed", "empty"):
            return _summary([ran])
    return None


def _summary(ran: Sequence[_Ran]) -> VerifyResult:
    failed = [one for one in ran if one.state in ("failed", "cut-short")]
    empty = tuple(one.name for one in ran if one.state == "empty")
    # pytest or unittest found no test at all, and nothing else ran one
    nothing = len(empty) == len(ran) and any(one.returncode == 5 for one in ran)
    code = failed[0].returncode if failed else 5 if nothing else None
    share = MAX_LOG_CHARS // len(ran)
    return VerifyResult(
        not failed and not nothing,
        "\n".join(_tail(one.log, share) for one in ran),
        tuple(one.name for one in ran),
        code,
        empty,
        tuple(one.name for one in ran if one.tested),
        tuple(sorted({name for one in ran for name in one.plugins})),
        cut_short=any(one.state == "cut-short" for one in ran),
        failed=tuple(one.name for one in failed),
        failures=tuple(failure for one in failed for failure in one.failures),
        explained=bool(failed) and all(one.explained for one in failed),
        flaky=tuple(name for one in ran for name in one.flaky),
    )


def show_command(argv: Sequence[str]) -> str:
    """A command as a person or an agent would type it."""
    return subprocess.list2cmdline(argv) if sys.platform == "win32" else shlex.join(argv)


def python_path(work: Path) -> str:
    """``PYTHONPATH`` for code in ``work``: its own ``src`` and itself, before any install."""
    return f"{work / 'src'}{_pathsep()}{work}"


def _pathsep() -> str:
    return ";" if sys.platform == "win32" else ":"


def _tail(text: str, limit: int = MAX_LOG_CHARS) -> str:
    # before the cut: it could leave the rest of a token that no pattern knows
    text = mask(text)
    return text if len(text) <= limit else "…(truncated)…\n" + text[-limit:]
