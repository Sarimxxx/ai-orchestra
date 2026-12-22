"""Running the project's pytest so that the project cannot stand in for it.

``python -m pytest`` in a worktree imports whatever the worktree calls ``pytest``, and its
output is text that the code under test can print too. So the checks start pytest through a
few lines of their own: the real pytest is imported before the project is importable, and
a plugin counts the results into a file outside the worktree.

The tests and the code still run in that process, so code written to attack exactly this
could reach the file. What this closes is every way that needs no such code: a module in
pytest's place, a printed summary, an early exit.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

#: Arguments: the result file, the project's folders (JSON), the import folders (JSON), then
#: pytest's own. It runs in the project's Python, which may be older than ours.
_LAUNCH = """
import sys
# first of all: the current folder is on the path already
sys.path[:] = [item for item in sys.path if item not in ("", ".")]
import importlib.util, json, os
result, roots, work = sys.argv[1], json.loads(sys.argv[2]), json.loads(sys.argv[3])
sys.argv[1:4] = []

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
if not own("pytest"):
    import pytest
sys.path[:0] = work
import pytest

class Count:
    passed = 0
    def pytest_runtest_logreport(self, report):
        if report.when == "call" and (report.passed or hasattr(report, "wasxfail")):
            self.passed += 1

count = Count()
sys.argv[0] = pytest.__file__
code = int(pytest.main(sys.argv[1:], plugins=[count]))
with open(result, "w", encoding="utf-8") as out:
    json.dump({"passed": count.passed, "plugins": plugins}, out)
sys.exit(code)
"""


@dataclass(frozen=True, slots=True)
class Counted:
    """What pytest reported; the default is a run that never came to its end."""

    passed: int = 0
    #: Top-level modules of the installed plugins that pytest loads by itself.
    plugins: tuple[str, ...] = ()


def wraps(command: Sequence[str]) -> bool:
    """Whether ``command`` is ``<python> [options] -m pytest …``."""
    if "-m" not in command[1:-1]:
        return False
    at = command.index("-m")
    return command[at + 1] == "pytest" and "-c" not in command[1:at]


def wrap(
    argv: Sequence[str], result: Path, roots: Sequence[Path], work: Sequence[Path], pycache: str
) -> tuple[str, ...]:
    """``argv`` (:func:`wraps`) as a start of the real pytest that counts into ``result``.

    ``-E``: with ``PYTHONPATH`` in effect the worktree could replace a module that Python
    imports while it starts. Programs that the tests start still get the variable."""
    at = list(argv).index("-m")
    options = ("-E", "-B", "-X", "utf8", "-X", f"pycache_prefix={pycache}")
    folders = [json.dumps([str(path) for path in paths]) for paths in (roots, work)]
    return (*argv[:at], *options, "-c", _LAUNCH, str(result), *folders, *argv[at + 2 :])


def read(result: Path) -> Counted:
    try:
        data = json.loads(result.read_text(encoding="utf-8"))
        return Counted(int(data["passed"]), tuple(map(str, data["plugins"])))
    except (OSError, ValueError, KeyError, TypeError):
        return Counted()
