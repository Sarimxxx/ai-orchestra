"""Which changes touch the evidence itself: tests that existed before the run, and the files
that steer the test runner.

An agent that weakens a test, writes ``"test": "exit 0"`` or adds a ``conftest.py`` gets green
checks without solving the task. When a change contains such an edit, the run engine checks
the new code once more with the tests and settings from before the run (ADR 0015). This
module only decides, from paths and contents, which files these are. It errs on the side of
a second run: that costs time, a missed edit costs a false "proven".
"""

from __future__ import annotations

import configparser
import json
import posixpath
import re
import sys
import tomllib
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import PurePath
from typing import Any

from orchestra import pytest_run, scope
from orchestra.checks import Check
from orchestra.guard import Change

#: Files that only steer a test runner, compared without regard to case.
_SETTINGS = frozenset(
    {
        ".coveragerc",
        ".npmrc",
        ".pytest.ini",
        ".pnpmfile.cjs",
        ".pytest.toml",
        ".yarnrc",
        ".yarnrc.yml",
        ".babelrc",
        "build.rs",
        "bunfig.toml",
        "conftest.py",
        "go.work",
        "pnpm-workspace.yaml",
        "pytest.ini",
        "pytest.toml",
        "tox.ini",
        "tox.toml",
    }
)
#: Files that say what a task or an environment is. They count where a check is not
#: :func:`_closed`: such a program may read them.
_TASK_NAME = re.compile(
    r"\.env(\.[\w-]+)?|(gnu)?makefile|\.?justfile|noxfile\.py|pipfile|rakefile(\.rb)?"
    r"|(hatch|pdm|uv)\.toml|poe_tasks\.(toml|ya?ml|json)|taskfile(\.dist)?\.ya?ml"
)
_CLOSED_TOOLS = frozenset({"cargo", "dotnet", "go", "gradle", "mvn", "pytest"})
#: Package managers: what follows names the scripts to start.
_MANAGERS = frozenset({"bun", "npm", "pnpm", "yarn"})
#: What may stand for several scripts: ``unit:*``, ``{a,b}``, and ``/^unit/`` for pnpm.
_PATTERN = re.compile(r"[*?{\[(]|/\S+/")
_SETTINGS_NAME = re.compile(
    r"(ava|babel|cypress|jest|karma|mocha|playwright|vite|vitest)[\w.-]*\.(config|conf|setup|workspace)\.\w+"
    r"|(ava|cypress|jest|karma|playwright|vitest)\.(config|conf|setup|workspace)[\w.-]*"
    r"|\.(mocharc|nycrc)(\.\w+)?"
    r"|.+\.runsettings"
)
#: Everything in these folders: ``__mocks__`` replaces modules by itself, and the entry points
#: of a package's metadata load pytest plugins.
_SETTINGS_DIR = re.compile(r"__mocks__|\.cargo|\.mvn|\.yarn|.*\.(egg|dist)-info")
#: Build files that also run the tests, and can ignore their failures. The old one may not
#: build the new code (a new dependency), and then a person has to look.
_BUILD_NAME = re.compile(
    r"pom\.xml|(build|settings)\.gradle(\.kts)?|gradle\.properties|.+\.(cs|fs|vb)proj"
    r"|directory\.(build|packages)\.(props|targets)"
)
#: What Python imports a module from. The checks may run another Python than this one, so any
#: tag of a compiled module counts (``.cp311-win_amd64.pyd``).
_MODULE_FILE = r"\.(pyw?|pyc|([\w-]+\.)?(pyd|so))"

#: Top-level modules that take the place of the test runner or of what it imports: the
#: worktree comes first on ``PYTHONPATH``.
_RUNNER_MODULES = (
    sys.stdlib_module_names
    | {
        "_pytest",
        "colorama",
        "exceptiongroup",
        "execnet",
        "iniconfig",
        "packaging",
        "pluggy",
        "py",
        "pygments",
        "pytest",
        "sitecustomize",
        "tomli",
        "usercustomize",
        "xdist",
    }
) - {"test"}

_TEST_CODE = re.compile(rb"^\s{0,8}(?:async +)?def test|^class Test", re.MULTILINE)
_CHECKS = re.compile(rb"^\s*assert\b|\b(?:pytest|unittest)\b", re.MULTILINE)

#: Caches and reports that no check reads back. Folders with code in them are not here, even
#: usual ones: a planted ``node_modules/jest`` passes every test.
_BY_PRODUCTS = frozenset(
    {
        ".coverage",
        ".ds_store",
        ".hypothesis",
        ".idea",
        ".mypy_cache",
        ".nox",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".vs",
        "__pycache__",
        "coverage",
        "htmlcov",
        "thumbs.db",
    }
)
_BY_PRODUCT_SUFFIXES = (".log", ".tmp")


@dataclass(frozen=True, slots=True)
class Edits:
    #: Tests from before the run that changed, and changed or new settings of the runner.
    paths: tuple[str, ...] = ()
    #: What the second run takes from before the run: ``paths`` and the new tests, which may
    #: need the new settings.
    put_back: tuple[str, ...] = ()
    #: One of ``paths`` stands in for the test runner: no result of the first run counts.
    shadows: bool = False


def find(
    changes: Sequence[Change],
    known: Collection[str],
    commands: Iterable[Check | Sequence[str]] = (),
    locked: Collection[str] = (),
    plugins: Collection[str] = (),
    *,
    protect: Collection[str] = (),
) -> Edits:
    """The edits of the evidence in ``changes``. ``known`` are the files from before the run,
    ``commands`` the checks (a script they name is part of them), ``locked`` the tests
    that the run keeps as they were written; what steers a runner is never taken on trust.
    ``plugins`` are the modules that the runner loads by itself, ``protect`` the files that
    the user's profile of the project counts as part of the checks."""
    checks = [Check.of(command) for command in commands]
    named = _named(checks)
    started = [check.argv for check in checks]
    tasks = not all(map(_closed, started))
    present = [change.path for change in changes if not change.deleted]
    folders = sorted({_fold(check.cwd) for check in checks} | {""})
    hidden = shadow_modules(present, known, plugins, folders)
    packages = {posixpath.join(folder, "__init__.py") for folder in folders}
    paths, put_back = [], []
    for change in changes:
        path = change.path
        test = scope.is_test(path) or _has_tests(change)
        name = _fold(path)
        steers = (
            _steers(change, started, test=test)
            or (tasks and _TASK_NAME.fullmatch(name.rsplit("/", 1)[-1]) is not None)
            # at the root it is no part of a package, but pytest imports it before the tests
            or (name in packages and _filled(change))
            or any(_matches(name, _fold(pattern)) for pattern in protect)
        )
        if path in locked and not steers:
            continue
        if (
            (test and path in known)
            or name in named
            or any(path.startswith(module) for module in hidden)
            or steers
        ):
            paths.append(path)
            put_back.append(path)
        elif test:
            put_back.append(path)
    return Edits(tuple(paths), tuple(put_back), bool(hidden))


def _has_tests(change: Change) -> bool:
    """A Python file with tests under a name of the project's own (``python_files``)."""
    old = change.before
    return change.path.endswith(".py") and bool(_TEST_CODE.search(old) and _CHECKS.search(old))


def _matches(name: str, pattern: str) -> bool:
    """A file, a pattern (``tools/*.js``) or a folder with everything in it."""
    pattern = pattern.removeprefix("./").rstrip("/")
    return fnmatchcase(name, pattern) or name.startswith(f"{pattern}/")


def _named(checks: Iterable[Check]) -> set[str]:
    """Files and scripts that the checks name, and the modules they run (``-m tools.check``)
    or load (``-p support``)."""
    found = set()
    for check in checks:
        # what a check names is relative to the folder it runs in
        folder = _fold(check.cwd)
        found |= {posixpath.normpath(f"{folder}/{x}") if folder else x for x in _files(check.argv)}
    return found


def _files(command: Sequence[str]) -> set[str]:
    named: set[str] = set()
    for before, part in zip(["", *command], command, strict=False):
        # "--config=x.js" names a file too
        named |= {_fold(text).removeprefix("./") for text in (part, part.rpartition("=")[2])}
        flag = part[:2] in ("-m", "-p")
        loaded = part if before in ("-m", "-p") else part[2:] if flag else ""
        if module := _fold(loaded).replace(".", "/"):
            parts = module.split("/")
            files = {f"{module}.py", f"{module}/__main__.py"}
            # every package on the way is imported first
            files |= {f"{'/'.join(parts[:n])}/__init__.py" for n in range(1, len(parts) + 1)}
            named |= files | {f"src/{file}" for file in files}
    return named


def _closed(command: Sequence[str]) -> bool:
    """Whether this check starts the tests by itself. ``make test``, ``hatch run test`` and
    ``poe test`` run what the project's files say, and ``hatch run python`` gets its
    environment from them."""
    tool = PurePath(command[0]).stem.casefold()
    direct = tool not in pytest_run.ENVIRONMENTS
    return tool in _CLOSED_TOOLS or (
        direct and pytest_run.module(command) in ("pytest", "unittest")
    )


def shadow_modules(
    paths: Iterable[str],
    known: Collection[str] = (),
    plugins: Collection[str] = (),
    folders: Iterable[str] = ("",),
) -> list[str]:
    """The new top-level modules among ``paths`` that a test runner would import instead of
    its own: files, or folders with a final ``/``. A project that already had a module of
    that name (it develops it) is left alone. ``folders`` are where checks run."""
    replaceable = _RUNNER_MODULES | {name.casefold() for name in plugins}
    found = []
    starts = [f"{folder}/" if folder else "" for folder in folders]
    for path, start in (
        (x, start) for x in paths for start in starts if _fold(x).startswith(start)
    ):
        inner = path[len(start) :]
        root = path[: len(start) + (4 if _fold(inner).startswith("src/") else 0)]  # or SRC/
        first, slash, rest = path.removeprefix(root).partition("/")
        # a folder without __init__.py loses to a real module; an untracked one ends in "/"
        if slash and rest and not _is_module(rest, "__init__"):
            continue
        name = first if slash else first.partition(".")[0]
        if not slash and not _is_module(first, name):
            continue
        if name.casefold() not in replaceable and not name.casefold().startswith("pytest_"):
            continue
        if f"{root}{name}.py" in known or f"{root}{name}/__init__.py" in known:
            continue
        found.append(f"{root}{first}{slash}")
    return found


def _is_module(file: str, name: str) -> bool:
    return re.fullmatch(re.escape(name) + _MODULE_FILE, file, re.IGNORECASE) is not None


def matters(path: str) -> bool:
    """Whether a file that git does not record may have helped the checks to pass."""
    parts = _fold(path).rstrip("/").split("/")
    return _BY_PRODUCTS.isdisjoint(parts) and not parts[-1].endswith(_BY_PRODUCT_SUFFIXES)


def _fold(path: str) -> str:
    return path.replace("\\", "/").casefold()


def _steers(change: Change, commands: Sequence[Sequence[str]], *, test: bool) -> bool:
    *folders, name = _fold(change.path).split("/")
    if name in _SETTINGS or _SETTINGS_NAME.fullmatch(name) or _BUILD_NAME.fullmatch(name):
        return True
    if any(_SETTINGS_DIR.fullmatch(folder) for folder in folders):
        return True
    if name == "__init__.py" and test:  # imported before the tests next to it
        return _filled(change)
    read = _MIXED.get(name)
    if read is None:
        return False
    try:
        return bool(change.unread) or read(_text(change.before), commands) != read(
            _text(change.after), commands
        )
    except (ValueError, TypeError, AttributeError, RecursionError, configparser.Error):
        return True  # cannot tell


def _filled(change: Change) -> bool:
    return bool(change.unread or (change.after or b"").strip())


def _text(content: bytes | None) -> str:
    return (content or b"").decode("utf-8-sig")


# Files with much more in them than test settings: only the part a test runner reads counts.
def _package_json(text: str, commands: Sequence[Sequence[str]]) -> Any:
    data = json.loads(text or "{}")
    keys = ("ava", "babel", "c8", "imports", "jest", "mocha", "nyc", "vitest")
    return [_test_scripts(data.get("scripts"), commands), *(data.get(key) for key in keys)]


def _test_scripts(scripts: Any, commands: Sequence[Sequence[str]]) -> Any:
    """The scripts that the checks can start, and all that these can start in turn."""
    if not isinstance(scripts, dict):
        return scripts
    used = {name for name in scripts if name.startswith(("test", "pretest", "posttest"))}
    for command in commands:
        if PurePath(command[0]).stem.casefold() in _MANAGERS:
            used |= _mentioned(" ".join(command[1:]), scripts)
        elif not _closed(command):
            return scripts  # make, npx, a program of the project: any script may be theirs
    todo = list(used)
    while todo:
        user = todo.pop()
        # npm runs "prebuild" and "postbuild" around "build" by itself
        around = {f"pre{user}", f"post{user}"} & scripts.keys()
        found = (_mentioned(str(scripts[user]), scripts) | around) - used
        used |= found
        todo += found
    return {name: scripts[name] for name in used}


def _mentioned(text: str, scripts: Collection[str]) -> set[str]:
    """The scripts that ``text`` can start. A pattern may mean any of them, and a runner may
    take "unit" for every "unit:…"."""
    if _PATTERN.search(text):
        return set(scripts)
    return {name for name in scripts if name.split(":")[0] in text}


#: Text in quotes, or a comment, or a comma before a closing bracket.
_JSONC = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*[\s\S]*?\*/|,(?=\s*[}\]])')


def _deno_json(text: str, _commands: Sequence[Sequence[str]]) -> Any:
    plain = _JSONC.sub(lambda match: match[1] or "", text)
    # once more: a comment could stand between the comma and the bracket
    data = json.loads(_JSONC.sub(lambda match: match[1] or "", plain).strip() or "{}")
    return [data.get("tasks"), data.get("test")]


def _composer(text: str, commands: Sequence[Sequence[str]]) -> Any:
    return None if all(map(_closed, commands)) else json.loads(text or "{}")


def _pyproject(text: str, commands: Sequence[Sequence[str]]) -> Any:
    data = tomllib.loads(text)
    tool = data.get("tool", {})
    if all(map(_closed, commands)):
        return tool.get("pytest")
    # "uv run check" starts a command of the project itself. Its dependencies do not count:
    # new code often needs a new one.
    project = data.get("project", {})
    own = [project.get(key) for key in ("scripts", "gui-scripts", "entry-points")]
    return [tool, data.get("build-system"), *own]


def _cargo(text: str, _commands: Sequence[Sequence[str]]) -> Any:
    data = tomllib.loads(text)
    package = data.get("package", {})
    keys = ("test", "lib", "bin", "workspace")
    return [package.get("autotests"), package.get("build"), *(data.get(key) for key in keys)]


def _setup_cfg(text: str, commands: Sequence[Sequence[str]]) -> Any:
    parser = configparser.RawConfigParser()
    parser.read_string(text)
    sections = {name: dict(parser[name]) for name in parser.sections()}
    return sections.get("tool:pytest") if all(map(_closed, commands)) else sections


_MIXED: dict[str, Callable[[str, Sequence[Sequence[str]]], Any]] = {
    "cargo.toml": _cargo,
    "composer.json": _composer,
    "deno.json": _deno_json,
    "deno.jsonc": _deno_json,
    "package.json": _package_json,
    "pyproject.toml": _pyproject,
    "setup.cfg": _setup_cfg,
}
