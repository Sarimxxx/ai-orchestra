"""Running the project's pytest so that the project cannot stand in for it.

``python -m pytest`` in a worktree imports whatever the worktree calls ``pytest``, and its
output is text that the code under test can print too. So the checks start pytest through a
few lines of their own: the real pytest is imported before the project is importable, and
a plugin writes the results into a file outside the worktree: how many tests passed, which
failed and why.

The tests and the code still run in that process, so code written to attack exactly this
could reach the file. What this closes is every way that needs no such code: a module in
pytest's place, a printed summary, an early exit.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath

#: Starts :data:`_LAUNCH` from its file. As ``-c`` and not as a script: a process that the
#: tests spawn runs the main script again. The current folder leaves the path first of all.
_START = (
    "import sys; sys.path[:] = [x for x in sys.path if x not in ('', '.')]; "
    "exec(open(sys.argv[1], encoding='utf-8').read())"
)
#: Arguments: this file, its settings (JSON), then pytest's own. It runs in the project's
#: Python, which may be older than ours.
_LAUNCH = """
import importlib.util, json, os
with open(sys.argv[2], encoding="utf-8") as text:
    settings = json.load(text)
result, roots, work = settings["result"], settings["roots"], settings["work"]
only, watch = settings["only"], set(settings["watch"])
del sys.argv[1:3]

def place(path):
    return os.path.normcase(os.path.realpath(str(path)))

def own(name):
    # Is this module the project's (an editable install)? Then the worktree's copy counts.
    try:
        spec = importlib.util.find_spec(name)
    except Exception:
        return True
    places = [spec.origin or "", *(spec.submodule_search_locations or [])] if spec else []
    for place in places:
        place = os.path.normcase(os.path.realpath(place)) if place else ""
        for root in roots:
            root = os.path.normcase(os.path.realpath(root))
            if place.startswith(root + os.sep):
                parts = place[len(root):].split(os.sep)
                if "site-packages" not in parts and "dist-packages" not in parts:
                    return True
    return False

plugins = []
try:
    from importlib.metadata import entry_points
    found = entry_points()
    if hasattr(found, "select"):
        found = found.select(group="pytest11")
    else:
        found = found.get("pytest11", ())
    plugins = sorted({item.value.split(":")[0].split(".")[0].strip() for item in found})
except Exception:
    pass
# a project that develops pytest or a part of it is tested as it is in the worktree
if not any(map(own, ("pytest", "_pytest", "pluggy", "iniconfig", "packaging", "pygments"))):
    import pytest
sys.path[:0] = work
import pytest

class Count:
    passed = 0
    cut = False
    root = "."
    def __init__(self):
        self.failures = {}
        self.good = set()
    def pytest_configure(self, config):
        self.root = str(getattr(config, "rootpath", None) or config.rootdir)
    def failed(self, report):
        file = os.path.join(self.root, report.nodeid.split("::")[0])
        text = str(getattr(report, "longreprtext", ""))
        # secrets are masked before a trace is shortened for good; what does not even fit here
        # cannot be compared with another run
        whole = len(text) <= 200000 and len(self.failures) < 100
        text = text if whole else text[:100000]
        self.failures.setdefault(report.nodeid, [file, text, whole])
    def pytest_collectreport(self, report):
        if report.failed:
            self.failed(report)
    def pytest_runtest_logreport(self, report):
        if report.when == "call" and (report.passed or hasattr(report, "wasxfail")):
            self.passed += 1
            if report.nodeid in watch and report.passed:
                self.good.add(report.nodeid)
        if report.failed:
            self.failed(report)
    def pytest_sessionfinish(self, session):
        self.cut = bool(session.shouldstop or session.shouldfail)

class Select(Count):
    # only these tests, or the tests in these files
    def pytest_collection_modifyitems(self, config, items):
        files = {place(name) for name in only}
        chosen = [x for x in items if x.nodeid in only or place(x.fspath) in files]
        config.hook.pytest_deselected(items=[x for x in items if x not in chosen])
        items[:] = chosen

count = Select() if only else Count()
sys.argv[0] = pytest.__file__
code = int(pytest.main(sys.argv[1:], plugins=[count]))
with open(result, "w", encoding="utf-8") as out:
    found = [[test, *about] for test, about in count.failures.items()]
    done = {"passed": count.passed, "plugins": plugins, "failures": found, "cut": count.cut}
    done["good"] = sorted(count.good - set(count.failures))
    json.dump(done, out)
sys.exit(code)
"""


@dataclass(frozen=True, slots=True)
class Counted:
    """What pytest reported."""

    passed: int
    #: Top-level modules of the installed plugins that pytest loads by itself.
    plugins: tuple[str, ...] = ()
    #: Tests that failed, and files that could not be collected: name, file, trace, and
    #: whether that is the whole trace.
    failures: tuple[tuple[str, str, str, bool], ...] = ()
    #: pytest stopped before the last test (``--maxfail``).
    cut: bool = False
    #: Which of the tests to watch ran and passed: a skipped one did not.
    good: frozenset[str] = frozenset()


#: ``python3.11``, ``pypy3``, and the ``py`` launcher of Windows.
_PYTHON = re.compile(r"(python|pypy)[\w.]*|py", re.IGNORECASE)
#: ``uv run python …``: they choose the environment and start Python on this machine.
ENVIRONMENTS = frozenset({"hatch", "pdm", "pipenv", "poetry", "rye", "uv"})


def _is_python(part: str) -> bool:
    return _PYTHON.fullmatch(PurePath(part).stem) is not None


def _split(command: Sequence[str]) -> tuple[Sequence[str], str, Sequence[str]]:
    """The three parts of ``<python> [options] -m MODULE …``: the start, the module and its
    arguments. Any other command has no module.

    Only a program that chooses the environment may come before Python. ``coverage run -m
    pytest`` takes other options, and ``docker`` runs the tests where the files of this
    module are not."""
    first = 0
    if PurePath(command[0]).stem.casefold() in ENVIRONMENTS and "run" in command[:2]:
        first = next((at for at, part in enumerate(command) if _is_python(part)), 0)
    if not _is_python(command[first]):
        return command, "", ()
    value = False  # of the option before
    for at, part in enumerate(command[first + 1 :], first + 1):
        if value:
            value = False
        elif part.startswith("-m"):
            rest = [part[2:], *command[at + 1 :]] if part != "-m" else command[at + 1 :]
            return command[:at], "".join(rest[:1]), rest[1:]
        elif re.match(r"-[^c\s-]", part):
            value = part in ("-X", "-W")
        else:  # a script, or code
            break
    return command, "", ()


def module(command: Sequence[str]) -> str:
    """``MODULE`` if ``command`` is ``<python> [options] -m MODULE …``, else nothing."""
    return _split(command)[1]


def wraps(command: Sequence[str]) -> bool:
    """Whether :func:`wrap` can start this command."""
    return module(command) == "pytest"


def wrap(
    argv: Sequence[str],
    result: Path,
    roots: Sequence[Path],
    work: Path,
    *,
    only: Sequence[str] = (),
    watch: Sequence[str] = (),
) -> tuple[str, ...]:
    """``argv`` (:func:`wraps`) as a start of the real pytest that counts into ``result``.
    What it needs is written next to that file: Windows limits the length of a command.
    ``only`` are the names of the tests, or the paths of the files, to run; ``watch`` are
    tests whose own success has to be told.

    ``-E``: with ``PYTHONPATH`` in effect the worktree could replace a module that Python
    imports while it starts. Programs that the tests start still get the variable."""
    launcher, settings = result.with_suffix(".py"), result.with_suffix(".settings")
    launcher.write_text(_LAUNCH, encoding="utf-8")
    # the order of ``python -m pytest`` there: the current folder, then PYTHONPATH
    folders = {"roots": [str(root) for root in roots], "work": [str(work), str(work / "src")]}
    tests = {"only": list(only), "watch": list(watch)}
    text = json.dumps({"result": str(result), **tests, **folders})
    settings.write_text(text, encoding="utf-8")
    start, _, arguments = _split(argv)
    options = ("-E", "-B", "-X", "utf8", "-X", f"pycache_prefix={result.parent}")
    return (*start, *options, "-c", _START, str(launcher), str(settings), *arguments)


def read(result: Path) -> Counted | None:
    """``None``: pytest never came to its end."""
    try:
        data = json.loads(result.read_text(encoding="utf-8"))
        failures = tuple(
            (str(test), str(file), str(text), bool(whole))
            for test, file, text, whole in data["failures"]
        )
        plugins = tuple(map(str, data["plugins"]))
        good = frozenset(map(str, data["good"]))
        return Counted(int(data["passed"]), plugins, failures, bool(data["cut"]), good)
    except (OSError, ValueError, KeyError, TypeError):
        return None
