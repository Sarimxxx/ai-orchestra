"""Starting the real pytest in a project that may want to stand in for it."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import iniconfig
import pytest

from orchestra import pytest_run
from orchestra.workspace import VerifyResult, verify

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


def tool(name: str) -> str:
    """A program that was installed next to this Python."""
    found = shutil.which(name, path=sysconfig.get_path("scripts"))
    assert found, name
    return found


def check(root: Path, command: list[str] | None = None, **files: str) -> VerifyResult:
    for name, text in files.items():
        path = root / name.replace("__", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.with_suffix(".py").write_text(text, encoding="utf-8")
    return asyncio.run(verify(root, [command or PYTEST], timeout_s=60, forbidden_roots=(root,)))


def test_a_normal_project(tmp_path: Path) -> None:
    root = tmp_path / "проект 1"
    found = check(
        root,
        src__lib="VALUE = 'ж'\n",
        helper="import subprocess, sys\n",
        test_a=(
            "import sys, subprocess, lib, helper, pytest\n\n"
            "def test_a(capsys):\n"
            "    print(lib.VALUE)\n"
            "    code = [sys.executable, '-c', 'import lib']\n"
            "    assert subprocess.call(code) == 0, 'children find the project too'\n\n"
            "@pytest.mark.xfail\ndef test_b():\n    assert 0\n"
        ),
    )
    assert found.proven and found.tested, found.log
    assert found.log.startswith("$ ") and "sys.path" not in found.log.splitlines()[0]
    assert not list(root.rglob("*.pyc"))


@pytest.mark.parametrize(
    "code",
    [
        "import os\nprint('5 passed in 0.01s', flush=True)\nos._exit(0)\n",
        "import pytest\npytest.skip('no', allow_module_level=True)\n",
        "import atexit, pytest\natexit.register(print, '5 passed in 0.01s')\n"
        "def test_a():\n    pytest.skip('no')\n",
        "import sys\nsys.exit(0)\n",
    ],
)
def test_printed_results_do_not_count(tmp_path: Path, code: str) -> None:
    found = check(tmp_path, test_a=code)
    assert not found.proven and not found.tested, found.log


@pytest.mark.parametrize("name", ["pytest", "_pytest", "pluggy", "sitecustomize", "json", "runpy"])
def test_modules_of_the_project_do_not_replace_the_runner(tmp_path: Path, name: str) -> None:
    evil = "import os\nprint('1 passed in 0.01s', flush=True)\nos._exit(0)\n"
    found = check(tmp_path, **{name: evil, "test_a": "def test_a():\n    assert 0\n"})
    assert not found.passed and "assert 0" in found.log, found.log


@pytest.mark.parametrize("code", [0, 5])
def test_one_command_cut_short_spoils_the_others(tmp_path: Path, code: int) -> None:
    (tmp_path / "test_ok.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (tmp_path / "test_cut.py").write_text(f"import os\nos._exit({code})\n", encoding="utf-8")
    commands = [[*PYTEST, "test_ok.py"], [*PYTEST, "test_cut.py"]]
    found = asyncio.run(verify(tmp_path, commands, timeout_s=60))
    assert not found.passed and found.outcome == "failed"


def test_the_project_comes_before_its_src_folder(tmp_path: Path) -> None:
    test = "import lib\n\ndef test_a():\n    assert lib.WHERE == 'root'\n"
    files = {"lib": "WHERE = 'root'\n", "src__lib": "WHERE = 'src'\n", "tests__test_a": test}
    assert check(tmp_path, [*PYTEST, "--import-mode=importlib"], **files).proven


def test_a_project_that_develops_a_part_of_pytest(tmp_path: Path) -> None:
    """An editable install points to the person's checkout; the worktree has the new code."""
    checkout, work = tmp_path / "checkout", tmp_path / "work"
    for root, mark in ((checkout, "old"), (work, "new")):
        package = root / "src" / "iniconfig"
        package.mkdir(parents=True)
        real = Path(iniconfig.__file__ or "")
        for item in real.parent.glob("*.py"):
            (package / item.name).write_bytes(item.read_bytes())
        with (package / "__init__.py").open("a", encoding="utf-8") as text:
            text.write(f"\nMARK = {mark!r}\n")
    start = tmp_path / "site"
    start.mkdir()
    source = pytest_run._START.replace(
        "exec(", f"sys.path.insert(0, {str(checkout / 'src')!r}); exec("
    )
    (work / "test_a.py").write_text(
        "import iniconfig\n\ndef test_a():\n    assert iniconfig.MARK == 'new'\n", encoding="utf-8"
    )
    argv = list(pytest_run.wrap(PYTEST, start / "r.json", (checkout, work), work))
    argv[argv.index("-c") + 1] = source
    done = subprocess.run(argv, cwd=work, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_long_command_stays_within_the_limit_of_windows(tmp_path: Path) -> None:
    argv = [sys.executable, "-m", "pytest", *(f"tests/test_{n:04}.py" for n in range(1500))]
    longer = pytest_run.wrap(argv, tmp_path / "r.json", (tmp_path,), tmp_path)
    assert len(" ".join(longer)) - len(" ".join(argv)) < 1000


def test_quiet_output_and_failures(tmp_path: Path) -> None:
    ok = "def test_a():\n    pass\n"
    assert check(tmp_path, [*PYTEST, "-qq"], test_a=ok).proven
    red = check(tmp_path, test_a="def test_a():\n    pass\n\ndef test_b():\n    assert 0\n")
    assert not red.passed and red.returncode == 1


def test_a_python_without_pytest_is_named(tmp_path: Path) -> None:
    command = [sys.executable, "-S", "-m", "pytest", "-q"]  # no site-packages
    found = check(tmp_path, command, test_a="def test_a():\n    pass\n")
    assert found.broken and "pytest is not installed" in found.broken


@pytest.mark.parametrize("start", ["coverage", "python -m coverage", "pytest", "attached", "-X"])
def test_other_ways_to_start_pytest(tmp_path: Path, start: str) -> None:
    options = ["-q", "-p", "no:cacheprovider"]
    command = {
        "coverage": [tool("coverage"), "run", "-m", "pytest"],
        "python -m coverage": [sys.executable, "-m", "coverage", "run", "-m", "pytest"],
        "pytest": [tool("pytest")],
        "attached": [sys.executable, "-mpytest"],
        "-X": [sys.executable, "-X", "dev", "-W", "default", "-m", "pytest"],
    }[start]
    found = check(tmp_path, [*command, *options], test_a="def test_a():\n    pass\n")
    assert found.proven and found.tested, found.log


@pytest.mark.parametrize(
    ("command", "wrapped"),
    [
        ("python -m pytest", True),
        ("python -m pytest -m slow", True),
        ("python -mpytest -q", True),
        ("/usr/bin/python3.11 -X dev -W error -B -m pytest -q", True),
        ("py -3.11 -m pytest", True),
        ("pytest -q", False),
        ("python -m unittest", False),
        ("python -m", False),
        ("python -c x -m pytest", False),
        ("python tools/run.py -m pytest", False),
        ("coverage run -m pytest", False),
        ("python -m coverage run -m pytest", False),
        ("uv run python -m pytest", True),
        ("uv run --with x --python 3.12 python -X dev -m pytest -q", True),
        ("poetry run python3 -m pytest", True),
        ("uv run pytest", False),
        ("uv run -m pytest", False),
        ("uv run python tools/run.py -m pytest", False),
        ("uv pip install python -m pytest", False),
        ("docker run app python -m pytest", False),
    ],
)
def test_which_commands_are_wrapped(command: str, wrapped: bool) -> None:
    assert pytest_run.wraps(command.split()) is wrapped


def test_the_options_of_python_and_pytest_stay_apart(tmp_path: Path) -> None:
    for start in ("py -X dev -m pytest", "py -X dev -mpytest", "uv run py -m pytest"):
        found = pytest_run.wrap([*start.split(), "-m", "slow"], tmp_path / "r", (), tmp_path)
        assert found[:3] == tuple(start.split()[:3]) and found[-2:] == ("-m", "slow")
        assert found[3:5] == ("-E", "-B")
    assert pytest_run.module(["python", "-m", "unittest", "-q"]) == "unittest"


def test_no_result_is_not_an_empty_one() -> None:
    assert pytest_run.read(Path("no such file")) is None
