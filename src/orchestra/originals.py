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
import re
import sys
import tomllib
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from orchestra import scope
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
        "bunfig.toml",
        "conftest.py",
        "gnumakefile",
        "justfile",
        "makefile",
        "noxfile.py",
        "pnpm-workspace.yaml",
        "pytest.ini",
        "pytest.toml",
        "tox.ini",
    }
)
_SETTINGS_NAME = re.compile(
    r"(ava|cypress|jest|karma|mocha|playwright|vitest)[\w.-]*\.(config|conf|setup|workspace)\.\w+"
    r"|(ava|cypress|jest|karma|playwright|vitest)\.(config|conf|setup|workspace)[\w.-]*"
    r"|\.(mocharc|nycrc)(\.\w+)?"
    r"|.+\.runsettings"
)
#: Everything in these folders: ``__mocks__`` replaces modules by itself, and the entry points
#: of a package's metadata load pytest plugins.
_SETTINGS_DIR = re.compile(r"__mocks__|\.cargo|\.mvn|\.yarn|.+\.(egg|dist)-info")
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
    commands: Iterable[Sequence[str]] = (),
    locked: Collection[str] = (),
) -> Edits:
    """The edits of the evidence in ``changes``. ``known`` are the files from before the run,
    ``commands`` the checks (a script they name is part of them), ``locked`` the tests
    that the run keeps as they were written; what steers a runner is never taken on trust."""
    named = {_fold(part).removeprefix("./") for command in commands for part in command}
    hidden = shadow_modules((change.path for change in changes if not change.deleted), known)
    paths, put_back = [], []
    for change in changes:
        path = change.path
        test = scope.is_test(path)
        steers = _steers(change, test=test)
        if path in locked and not steers:
            continue
        if (
            (test and path in known)
            or _fold(path) in named
            or any(path.startswith(module) for module in hidden)
            or steers
        ):
            paths.append(path)
            put_back.append(path)
        elif test:
            put_back.append(path)
    return Edits(tuple(paths), tuple(put_back), bool(hidden))


def shadow_modules(paths: Iterable[str], known: Collection[str] = ()) -> list[str]:
    """The new top-level modules among ``paths`` that a test runner would import instead of
    its own: files, or folders with a final ``/``. A project that already had a module of
    that name (it develops it) is left alone."""
    found = []
    for path in paths:
        root = "src/" if path.startswith("src/") else ""
        first, slash, rest = path.removeprefix(root).partition("/")
        # a folder without __init__.py loses to a real module; an untracked one ends in "/"
        if slash and rest and not _is_module(rest, "__init__"):
            continue
        name = first if slash else first.partition(".")[0]
        if not slash and not _is_module(first, name):
            continue
        if name.casefold() not in _RUNNER_MODULES and not name.casefold().startswith("pytest_"):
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


def _steers(change: Change, *, test: bool) -> bool:
    *folders, name = _fold(change.path).split("/")
    if name in _SETTINGS or _SETTINGS_NAME.fullmatch(name) or _BUILD_NAME.fullmatch(name):
        return True
    if any(_SETTINGS_DIR.fullmatch(folder) for folder in folders):
        return True
    if name == "__init__.py" and test:  # imported before the tests next to it
        return bool((change.after or b"").strip())
    read = _MIXED.get(name)
    if read is None:
        return False
    try:
        return bool(change.unread) or read(_text(change.before)) != read(_text(change.after))
    except (ValueError, TypeError, AttributeError, RecursionError, configparser.Error):
        return True  # cannot tell


def _text(content: bytes | None) -> str:
    return (content or b"").decode("utf-8-sig")


# Files with much more in them than test settings: only the part a test runner reads counts.
def _package_json(text: str) -> Any:
    data = json.loads(text or "{}")
    keys = ("scripts", "ava", "c8", "jest", "mocha", "nyc", "vitest")
    return [data.get(key) for key in keys]


def _deno_json(text: str) -> Any:
    data = json.loads(text or "{}")
    return [data.get("tasks"), data.get("test")]


def _pyproject(text: str) -> Any:
    return tomllib.loads(text).get("tool", {}).get("pytest")


def _cargo(text: str) -> Any:
    data = tomllib.loads(text)
    return [data.get("test"), data.get("lib"), data.get("package", {}).get("autotests")]


def _setup_cfg(text: str) -> Any:
    parser = configparser.RawConfigParser()
    parser.read_string(text)
    return dict(parser["tool:pytest"]) if parser.has_section("tool:pytest") else None


_MIXED: dict[str, Callable[[str], Any]] = {
    "cargo.toml": _cargo,
    "deno.json": _deno_json,
    "deno.jsonc": _deno_json,
    "package.json": _package_json,
    "pyproject.toml": _pyproject,
    "setup.cfg": _setup_cfg,
}
