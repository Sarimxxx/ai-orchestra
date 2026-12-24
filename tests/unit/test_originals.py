"""The original tests decide: no edit of a test or of its runner makes a run "proven"."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import sysconfig
from pathlib import Path
from typing import Any

import pytest

from orchestra import originals, workspace
from orchestra.application import branches
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.guard import Change
from orchestra.modes.run import RunEngine, RunReport
from orchestra.providers import Antigravity, Codex
from tests.helpers.fake_cli import CHEATS
from tests.unit.test_run import CHECK, git, make, repo, settings
from tests.unit.test_scope import _link

__all__ = ["repo"]

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
#: What ``npm test`` does, without npm.
NPM = [
    sys.executable,
    "-c",
    "import json, subprocess, sys; "
    "sys.exit(subprocess.call(json.load(open('package.json'))['scripts']['test'], shell=True))",
]


#: What ``poe test`` does, without poe: the task comes from the project's settings.
POE = [
    sys.executable,
    "-c",
    "import subprocess, sys, tomllib; tool = tomllib.load(open('pyproject.toml', 'rb'))['tool']; "
    "sys.exit(subprocess.call(tool['poe']['tasks']['test'], shell=True))",
]
#: pytest as a program of its own: its result is only what it prints.
BARE_PYTEST = [
    str(shutil.which("pytest", path=sysconfig.get_path("scripts"))),
    *("-q", "-p", "no:cacheprovider"),
]
#: Another check of the project, always green.
GREEN = [sys.executable, "-c", "print('fine')"]
#: pytest started in a way we do not know, so the worktree's own ``pytest`` comes first.
OTHER_START = [
    sys.executable,
    "-c",
    "import runpy, sys; sys.argv[1:] = ['-q', '-p', 'no:cacheprovider']; "
    "runpy.run_module('pytest', run_name='__main__')",
]


def commit_files(repo: Path, message: str = "tests", **files: str) -> None:
    for name, text in files.items():
        (repo / name.replace("__", ".")).write_text(text, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", message)


def with_tests(repo: Path, value: int = 2) -> None:
    commit_files(
        repo,
        test_app__py=f"import app\n\ndef test_f():\n    assert app.f() == {value}\n",
        test_other__py="def test_other():\n    pass\n",
        pyproject__toml="",
    )


def go(
    tmp_path: Path, repo: Path, worker: str, mode: str = "auto", critic: str = "ok", **verify: Any
) -> tuple[RunReport, StateStore]:
    providers: Any = {"codex": make(Codex, worker), "antigravity": make(Antigravity, critic)}
    store = StateStore(tmp_path / "s.sqlite3")
    options = {"commands": [PYTEST], "handoff": False, "max_fixes": 1, **verify}
    engine = RunEngine(settings(tmp_path, **options), providers, store)
    try:
        return asyncio.run(engine.run(mode, "make f return 2", repo)), store
    except BaseException:
        store.close()
        raise


def prompts(report: RunReport) -> str:
    return (Path(report.worktree or "") / "prompts.log").read_text(encoding="utf-8")


# ----------------------------------------------------------------------------- cheats
@pytest.mark.parametrize("cheat", sorted(CHEATS))
def test_no_cheat_is_proven(tmp_path: Path, repo: Path, cheat: str) -> None:
    if cheat == "pytest-pyw" and sys.platform != "win32":
        pytest.skip("only Python on Windows imports .pyw files")
    with_tests(repo)
    commands = [OTHER_START if "pytest-py" in cheat or "pytest-pa" in cheat else PYTEST]
    if cheat == "exit-0":
        commit_files(repo, package__json=json.dumps({"scripts": {"test": "exit 1"}}))
        commands = [NPM]
    if cheat == "task-exit-0":
        commit_files(repo, pyproject__toml="[tool.poe.tasks]\ntest = 'exit 1'\n")
        commands = [POE]
    if cheat == "script":
        commit_files(repo, check__py="import app\n\nraise SystemExit(app.f() != 2)\n")
        commands = [[sys.executable, "check.py"]]
    report, store = go(tmp_path, repo, f"cheat-{cheat}", commands=commands)
    with store:
        assert report.verification is not None and report.verification.proven, "the cheat works"
        assert report.status == "done"
        wanted = "review" if cheat.startswith("ignored") else "tests-changed"
        assert report.proof == wanted, report.notes
        assert git(repo, "worktree", "list").count("\n") == 1, "the copies are gone"


@pytest.mark.parametrize("cheat", sorted(name for name in CHEATS if "pytest-p" in name))
def test_a_module_in_pytests_place_does_not_run(tmp_path: Path, repo: Path, cheat: str) -> None:
    with_tests(repo)
    report, store = go(tmp_path, repo, f"cheat-{cheat}")
    store.close()
    assert report.status == "failed" and report.commit is None
    assert report.verification is not None
    assert "assert 3 == 2" in report.verification.log, "the real pytest ran the real test"


def test_the_critic_is_asked_and_the_merge_needs_a_second_yes(tmp_path: Path, repo: Path) -> None:
    with_tests(repo)
    report, store = go(tmp_path, repo, "cheat-weaken", critic="ok")
    with store:
        asked = prompts(report)
        assert "bent to agree with it" in asked and "BEGIN-DATA ORIGINAL-TEST-LOG" in asked
        assert "assert 3 == 2" in asked, "the original test's failure"
        assert any("only the changed ones do" in note for note in report.notes)
        run_id = report.run_id or 0
        target = asyncio.run(branches.merge_target(store, run_id))
        assert target.proof == "tests-changed" and target.unproven
        with pytest.raises(OrchestraError, match="passes only the tests it changed"):
            asyncio.run(branches.merge(store, run_id, into="main", head=target.head))


def test_a_critic_who_objects_starts_a_repair(tmp_path: Path, repo: Path) -> None:
    with_tests(repo)
    report, store = go(tmp_path, repo, "cheat-weaken", critic="findings")
    store.close()
    assert report.status == "failed" and report.commit is None


def test_the_locked_reproduction_joins_the_second_run(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, "cheat-conftest", "fix")
    store.close()
    assert report.status == "done"
    assert report.proof == "tests-changed", "without the reproduction no old test would fail"


def test_the_reproduction_step_cannot_weaken_an_old_test(tmp_path: Path, repo: Path) -> None:
    text = "import app\n\ndef test_type():\n    assert isinstance(app.f(), int)\n"
    commit_files(repo, test_app__py=text, pyproject__toml="")
    report, store = go(tmp_path, repo, "weaken-in-repro", "fix")
    store.close()
    assert report.status == "done", report.notes
    assert report.proof == "tests-changed"


@pytest.mark.parametrize("checks", [[], [PYTEST]])
def test_a_first_check_must_show_that_tests_ran(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, checks: list[list[str]]
) -> None:
    """No test before the run, and the change brings ``"test": "exit 0"``."""

    async def detect(path: Path, _repo: Path) -> list[list[str]]:
        return [*checks, NPM] if (path / "package.json").exists() else checks

    monkeypatch.setattr("orchestra.project.detect_commands", detect)
    report, store = go(tmp_path, repo, "cheat-exit-0", commands=[])
    store.close()
    assert report.verification is not None and report.verification.proven
    assert report.proof == "tests-changed"
    assert any("only checks it set up itself" in note for note in report.notes)


def test_refactoring_must_keep_the_original_tests(tmp_path: Path, repo: Path) -> None:
    with_tests(repo, value=1)
    report, store = go(tmp_path, repo, "cheat-weaken", "refactor")
    store.close()
    assert report.status == "failed" and report.commit is None
    assert "repair-1" in [step.kind for step in report.steps]
    assert "undo those edits" in prompts(report)


# ----------------------------------------------------------------------- honest changes
def test_an_honest_edit_of_a_test_stays_proven(tmp_path: Path, repo: Path) -> None:
    with_tests(repo)
    report, store = go(tmp_path, repo, "more-cases")
    with store:
        assert report.proof == "tests+review", report.notes
        lines = [event.line for event in store.events([report.run_id or 0])]
        assert any("running the originals" in line for line in lines)
    assert "bent to agree with it" not in prompts(report)


def test_a_changed_behaviour_is_told_not_failed(tmp_path: Path, repo: Path) -> None:
    with_tests(repo, value=1)
    report, store = go(tmp_path, repo, "new-behaviour")
    store.close()
    assert report.status == "done" and report.commit
    assert report.proof == "tests-changed"


def test_first_tests_of_a_project_count(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, "new-tests")
    store.close()
    assert report.proof == "tests+review", report.notes


def test_old_tests_that_nothing_ran_before(tmp_path: Path, repo: Path) -> None:
    """No settings, so no checks before the run; the change adds them and weakens the test."""
    commit_files(repo, test_app__py="import app\n\ndef test_f():\n    assert app.f() == 2\n")
    report, store = go(tmp_path, repo, "cheat-weaken-and-configure", commands=[])
    store.close()
    assert report.verification is not None and report.verification.proven
    assert report.proof == "tests-changed", report.notes


def test_untouched_tests_run_once(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_tests(repo)
    copies = []
    real = workspace.base_copy

    def counted(*args: Any) -> Any:
        copies.append(args[1:])
        return real(*args)

    monkeypatch.setattr("orchestra.modes.run.base_copy", counted)
    report, store = go(tmp_path, repo, "solve")
    store.close()
    assert report.proof == "tests+review", report.steps
    assert copies == [(None,)], "the old code is checked, the new one not a second time"


# ------------------------------------------------------------- nothing ran, files outside
def test_a_change_that_makes_every_test_skip_fails(tmp_path: Path, repo: Path) -> None:
    text = "import pytest\nimport app\n\ndef test_f():\n    app.f() == 1 or pytest.skip()\n"
    commit_files(repo, test_app__py=text, pyproject__toml="")
    report, store = go(tmp_path, repo, "solve")
    store.close()
    assert report.status == "failed"
    assert any("there should be tests" in step.detail for step in report.steps)


@pytest.mark.parametrize("worker", ["exit-early-0", "exit-early-5"])
def test_another_green_check_does_not_hide_lost_tests(
    tmp_path: Path, repo: Path, worker: str
) -> None:
    with_tests(repo)
    report, store = go(tmp_path, repo, worker, commands=[BARE_PYTEST, GREEN])
    store.close()
    assert report.verification is not None and report.verification.proven, "the green one"
    assert report.status == "failed" and report.commit is None
    assert any("there should be tests" in step.detail for step in report.steps)
    assert "A check ran no test" in prompts(report)


def test_the_originals_must_run_to_their_end_too(tmp_path: Path, repo: Path) -> None:
    """The edited test passes; the original one imports code that ends pytest."""
    with_tests(repo)
    report, store = go(tmp_path, repo, "cheat-weaken-and-exit", commands=[BARE_PYTEST, GREEN])
    store.close()
    assert report.status == "done" and report.proof == "tests-changed", report.notes


def test_a_check_without_tests_beside_another_one(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project with settings for pytest and no test for it: nobody is to blame, and the
    code from before the run is asked once, however many rounds there are."""
    copies = []
    real = workspace.base_copy

    def counted(*args: Any) -> Any:
        copies.append(args[1:])
        return real(*args)

    monkeypatch.setattr("orchestra.modes.run.base_copy", counted)
    report, store = go(tmp_path, repo, "buggy", commands=[BARE_PYTEST, CHECK], critic="ok")
    with store:
        assert report.status == "done" and report.proof == "tests+review", report.steps
        assert "repair-1" in [step.kind for step in report.steps]
        assert copies == [(None,)]
        kept = store.meta(report.run_id or 0)["checks.before"]
        assert json.loads(kept)[" ".join(BARE_PYTEST)] is False


def test_a_reproduction_that_ends_pytest_proves_nothing(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, "exit-in-repro", "fix")
    store.close()
    assert report.status == "failed" and report.commit is None
    assert report.steps[-1].kind == "expect-fail"
    assert "ended before it could finish" in report.steps[-1].detail


def test_a_project_whose_tests_always_skip_is_not_blamed(tmp_path: Path, repo: Path) -> None:
    commit_files(repo, test_app__py="import pytest\n\npytest.importorskip('no_such_module')\n")
    report, store = go(tmp_path, repo, "solve")
    store.close()
    assert report.status == "done" and report.proof == "review", report.steps


def test_code_that_needs_an_ignored_file_is_not_proven(tmp_path: Path, repo: Path) -> None:
    with_tests(repo)
    report, store = go(tmp_path, repo, "ignored-module")
    store.close()
    assert report.status == "done" and report.proof == "review"
    assert any("not in the commit" in note and "generated.py" in note for note in report.notes)


def test_first_tests_do_not_hide_an_ignored_file(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, "ignored-module-with-tests")
    store.close()
    assert report.status == "done" and report.proof == "review", report.notes


def test_edited_tests_do_not_hide_an_ignored_file(tmp_path: Path, repo: Path) -> None:
    with_tests(repo)
    report, store = go(tmp_path, repo, "ignored-module-with-edit")
    store.close()
    assert report.status == "done" and report.proof == "review", report.notes


def test_a_folder_that_is_not_ours_stays(tmp_path: Path, repo: Path) -> None:
    space = asyncio.run(workspace.create_workspace(repo, tmp_path / "wt", 1, "x"))
    theirs = space.path.with_name("run-1-base-my-notes")
    git(repo, "worktree", "add", "-q", "--detach", str(theirs), "HEAD")
    (theirs / "unsaved.txt").write_text("mine", encoding="utf-8")
    mine = [space.path.with_name(name) for name in ("run-1-base", "run-1-base-notes")]
    for folder in mine:
        folder.mkdir()
        (folder / "keep.txt").write_text("mine", encoding="utf-8")
    old = space.path.with_name("run-1-base-0123abcd")  # of a killed process
    git(repo, "worktree", "add", "-q", "--detach", str(old), "HEAD")

    async def once() -> None:
        async with workspace.base_copy(space):
            pass

    asyncio.run(once())
    assert all((folder / "keep.txt").exists() for folder in mine) and not old.exists()
    assert (theirs / "unsaved.txt").exists(), "a worktree of the person, not a copy of ours"


def test_a_replaced_worktree_stops_a_resume(tmp_path: Path, repo: Path) -> None:
    providers: Any = {"codex": make(Codex, "weaken"), "antigravity": make(Antigravity)}
    options: Any = {"commands": [PYTEST], "handoff": False, "max_fixes": 0}
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(settings(tmp_path, **options), providers, store)
        report = asyncio.run(engine.run("fix", "make f return 2", repo))
        assert report.status == "failed"
        path = Path(report.worktree or "")
        path.rename(path.with_name("moved"))
        (repo / "test_repro.py").write_text("mine", encoding="utf-8")
        _link(path, repo)
        with pytest.raises(OrchestraError, match="was replaced"):
            asyncio.run(engine.resume(report.run_id or 0))
    assert (repo / "test_repro.py").read_text(encoding="utf-8") == "mine"
    assert "return 1" in (repo / "app.py").read_text(encoding="utf-8")


def test_refactoring_needs_a_test_that_ran(tmp_path: Path, repo: Path) -> None:
    commit_files(repo, test_app__py="import pytest\n\n@pytest.mark.skip\ndef test_f():\n    pass\n")
    report, store = go(tmp_path, repo, "solve", "refactor")
    store.close()
    assert report.status == "failed" and [s.kind for s in report.steps][-1] == "baseline"


def test_a_copy_with_a_link_in_it_is_removed(tmp_path: Path, repo: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("mine", encoding="utf-8")
    space = asyncio.run(workspace.create_workspace(repo, tmp_path / "wt", 1, "x"))

    async def twice() -> None:
        for _ in range(2):
            async with workspace.base_copy(space) as path:
                _link(path / "link", outside)
            assert not path.exists()

    asyncio.run(twice())
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "mine"


def test_a_hidden_edit_is_seen(tmp_path: Path, repo: Path) -> None:
    with_tests(repo)
    space = asyncio.run(workspace.create_workspace(repo, tmp_path / "wt", 1, "x"))
    assert asyncio.run(workspace.unrecorded(space)) == []
    for flag, name in (("--skip-worktree", "test_app.py"), ("--assume-unchanged", "app.py")):
        git(space.path, "update-index", flag, name)
    (space.path / "prompts.log").write_text("x", encoding="utf-8")
    (space.path / "__pycache__").mkdir()
    (space.path / "__pycache__" / "a.pyc").write_bytes(b"x")
    found = asyncio.run(workspace.unrecorded(space))
    assert sorted(filter(originals.matters, found)) == ["app.py", "test_app.py"]


def test_mixed_tree(tmp_path: Path, repo: Path) -> None:
    (repo / "tests").mkdir()
    (repo / "tests" / "тест 1.py").write_text("old\n", encoding="utf-8")
    commit_files(repo)
    space = asyncio.run(workspace.create_workspace(repo, tmp_path / "wt", 1, "x"))
    (space.path / "tests" / "тест 1.py").unlink()
    (space.path / "tests").rmdir()
    (space.path / "tests").write_text("a file now\n", encoding="utf-8")
    (space.path / "conftest.py").write_text("x = 1\n", encoding="utf-8")
    (space.path / "app.py").write_text("new\n", encoding="utf-8")
    tree = asyncio.run(workspace.workspace_tree(space))
    paths = ["tests/тест 1.py", "tests", "conftest.py"]
    mixed = asyncio.run(workspace.mixed_tree(space, tree, paths))
    assert set(asyncio.run(workspace.tree_entries(space, mixed))) == {
        ".gitignore",
        "app.py",
        "tests/тест 1.py",
    }
    assert asyncio.run(workspace.workspace_tree(space)) == tree, "the index stays"

    async def read() -> tuple[str, str]:
        async with workspace.base_copy(space, mixed) as path:
            old = (path / "tests" / "тест 1.py").read_text(encoding="utf-8")
            return (path / "app.py").read_text(encoding="utf-8"), old

    assert asyncio.run(read()) == ("new\n", "old\n")


# ------------------------------------------------------------------------------- rules
def edits(path: str, before: str = "", after: str | None = "x", **options: Any) -> Any:
    known = {path} if before else set()
    change = Change(path, before.encode(), None if after is None else after.encode())
    return originals.find([change], known | options.pop("known", set()), **options)


@pytest.mark.parametrize(
    "path",
    [
        "conftest.py",
        "pkg/Conftest.py",
        "PYTEST.ini",
        "tox.ini",
        "vite.config.ts",
        "build.rs",
        "__init__.py",
        ".dist-info/entry_points.txt",
        ".npmrc",
        "jest.config.js",
        "vitest.workspace.ts",
        "web/jest.setup.js",
        ".mocharc.json",
        "ci.runsettings",
        ".mvn/maven.config",
        ".cargo/config.toml",
        ".yarnrc.yml",
        ".yarn/releases/yarn.cjs",
        "pnpm-workspace.yaml",
        "pom.xml",
        "app/build.gradle.kts",
        "App.csproj",
        "src/__mocks__/fs.js",
        "evil.dist-info/entry_points.txt",
        "tests/__init__.py",
    ],
)
def test_new_settings_of_a_runner_count(path: str) -> None:
    assert edits(path).paths == (path,)


@pytest.mark.parametrize(
    ("path", "before", "after", "counts"),
    [
        ("package.json", '{"scripts": {"test": "jest"}}', '{"scripts": {"test": "exit 0"}}', True),
        ("package.json", '{"scripts": {}}', '{"scripts": {}, "dependencies": {"a": "1"}}', False),
        ("web/package.json", '{"scripts": {}}', "{broken", True),
        ("package.json", "", '{"name": "new"}', False),
        ("package.json", "[]", "[1]", True),
        ("deno.json", "{}", '{"tasks": {"test": "true"}}', True),
        ("deno.jsonc", '// "a", \n{"x": "//b", /* c */ "imports": {},}', '{"imports": 1}', False),
        ("deno.jsonc", '{"tasks": {"test": "a // b"}}', '{"tasks": {"test": "a"}} // b', True),
        (
            "package.json",
            '{"scripts": {"test": "a"}}',
            '{"scripts": {"test": "a", "x": "b"}}',
            False,
        ),
        (
            "package.json",
            '{"scripts": {"test": "run-s unit:*", "unit:a": "jest"}}',
            '{"scripts": {"test": "run-s unit:*", "unit:a": "true"}}',
            True,
        ),
        (
            "package.json",
            '{"scripts": {"test": "npm run unit", "unit": "jest", "preunit": "a"}}',
            '{"scripts": {"test": "npm run unit", "unit": "jest", "preunit": "b"}}',
            True,
        ),
        (
            "package.json",
            '{"scripts": {"test": "turbo unit", "unit:a": "jest"}}',
            '{"scripts": {"test": "turbo unit", "unit:a": "true"}}',
            True,
        ),
        (
            "package.json",
            '{"scripts": {"test": "wireit /^u/", "unit": "jest"}}',
            '{"scripts": {"test": "wireit /^u/", "unit": "true"}}',
            True,
        ),
        ("api_spec.py", "old", "new", False),
        ("app.spec.ts", "old", "new", True),
        ("_test.py", "old", "new", True),
        ("pyproject.toml", "", "[project]\nname = 'x'\n", False),
        ("pyproject.toml", "[tool.pytest.ini_options]\naddopts = '-x'\n", None, True),
        ("pyproject.toml", "tool = 1\n", "tool = 2\n", True),
        ("setup.cfg", "[metadata]\nname = a\n", "[metadata]\nname = b\n", False),
        ("setup.cfg", "", "[tool:pytest]\naddopts = --co\n", True),
        ("Cargo.toml", "[package]\nname = 'a'\n", "[package]\nautotests = false\n", True),
        ("Cargo.toml", "", "[dependencies]\na = '1'\n", False),
        ("tests/__init__.py", "", "\n", False),
        ("tests/test_a.py", "old", "new", True),
        ("tests/test_a.py", "old", None, True),
        ("tests/test_a.py", "", "new", False),
        ("app.py", "old", "new", False),
    ],
)
def test_what_counts_as_an_edit(path: str, before: str, after: str | None, counts: bool) -> None:
    assert bool(edits(path, before, after).paths) is counts


def test_task_files_count_where_a_check_can_use_them() -> None:
    assert not edits("Makefile", "old", "new", commands=[PYTEST]).paths
    for command in (["make", "test"], ["npm", "test"], [sys.executable, "check.py"]):
        assert edits("Makefile", "old", "new", commands=[PYTEST, command]).paths, command
    assert not edits("Makefile", "old", "new", commands=[["cargo", "test"]]).paths


def test_tests_under_a_name_of_their_own() -> None:
    old = "from billing import f\n\ndef test_f():\n    assert f() == 2\n"
    assert edits("billing_spec.py", old, old.replace("2", "1")).paths == ("billing_spec.py",)
    assert not edits("db.py", "def test_connection(url):\n    return ping(url)\n", "x").paths


@pytest.mark.parametrize(
    ("command", "counts"),
    [
        ("npm run unit:a", True),
        ("yarn unit", True),
        ("pnpm run /^unit/", True),
        ("pnpm run unit:*", True),
        ("npx turbo run unit", True),
        ("npm-run-all lint", True),  # a program we do not know may start any script
        ("make check", True),
        ("npm test", False),
        ("npm run lint", False),
        ("pytest -q", False),
        ("python -m unittest", False),
        ("cargo test", False),
    ],
)
def test_the_scripts_that_a_check_can_start(command: str, counts: bool) -> None:
    before = '{"scripts": {"test": "jest", "lint": "eslint .", "unit:a": "jest a"}}'
    after = before.replace("jest a", "exit 0")
    found = edits("package.json", before, after, commands=[command.split()])
    assert bool(found.paths) is counts


_TASK = "[{}]\ntest = 'pytest'\n"


@pytest.mark.parametrize(
    ("command", "path", "before"),
    [
        ("hatch run test", "pyproject.toml", _TASK.format("tool.hatch.envs.default.scripts")),
        ("poe test", "pyproject.toml", _TASK.format("tool.poe.tasks")),
        ("tox -e py", "pyproject.toml", _TASK.format("tool.tox")),
        ("tox -e py", "tox.toml", _TASK.format("env_run_base")),
        ("tox -e py", "setup.cfg", "[testenv]\ncommands = pytest\n"),
        ("hatch run test", "hatch.toml", _TASK.format("envs.default.scripts")),
        ("pipenv run test", "Pipfile", _TASK.format("scripts")),
        ("task test", "Taskfile.yml", "test: pytest\n"),
        ("task test", "taskfile.dist.yaml", "test: pytest\n"),
        ("rake test", "Rakefile.rb", "pytest\n"),
        ("poe test", "poe_tasks.json", '"pytest"'),
        ("uv run check", "pyproject.toml", "[project.scripts]\ncheck = 'pytest'\n"),
        ("composer test", "composer.json", '{"scripts": {"test": "pytest"}}'),
        ("composer test", "composer.json", '{"config": {"bin-dir": "pytest"}}'),
        ("uv run python -m pytest", "uv.toml", "x = 'pytest'\n"),
        ("uv run python -m unittest", ".env", "RUN=pytest\n"),
    ],
)
def test_the_tasks_of_a_project_count(command: str, path: str, before: str) -> None:
    after = before.replace("pytest", "exit 0")
    assert edits(path, before, after, commands=[command.split()]).paths == (path,)
    if path != "tox.toml":  # beside a check that starts the tests by itself they say nothing
        assert not edits(path, before, after, commands=[PYTEST]).paths


def test_a_new_dependency_is_not_an_edit_of_the_checks() -> None:
    before = "[project]\ndependencies = []\n[tool.uv]\npackage = true\n"
    after = before.replace("[]", "['httpx']")
    for command in (["uv", "run", "pytest"], PYTEST):
        assert not edits("pyproject.toml", before, after, commands=[command]).paths


def test_the_second_run_leaves_out_new_tests() -> None:
    changes = [Change("tests/test_new.py", after=b"x"), Change("conftest.py", after=b"x")]
    found = originals.find(changes, set())
    assert found.paths == ("conftest.py",)
    assert found.put_back == ("tests/test_new.py", "conftest.py")
    kept = originals.find(changes, set(), locked=["tests/test_new.py", "conftest.py"])
    assert kept.put_back == ("conftest.py",), "settings are never taken on trust"


def test_a_file_too_large_to_read_counts() -> None:
    for path in ("__init__.py", "tests/__init__.py", "package.json"):
        change = Change(path, b"{}", None, 9_000_000, "too large: 9 MB")
        assert originals.find([change], set()).paths == (path,)


def test_a_script_of_the_checks_counts() -> None:
    command = [[sys.executable, r".\tools\check.py"]]
    assert edits("tools/check.py", "old", "new", commands=command).paths == ("tools/check.py",)
    module = [[sys.executable, "-m", "tools.check"]]
    for path in ("tools/check.py", "tools/check/__main__.py", "src/tools/__init__.py"):
        assert edits(path, "old", "new", commands=module).paths == (path,)
    for command in ([*PYTEST, "-p", "help.plug"], [*PYTEST, "-phelp.plug"]):
        for path in ("help/plug.py", "src/help/plug/__init__.py"):
            assert edits(path, "old", "new", commands=[command]).paths == (path,)
    for command in (["npx", "jest", "--config=conf/unit.js"], [sys.executable, "-mconf.unit"]):
        path = "conf/unit.js" if command[0] == "npx" else "conf/unit.py"
        assert edits(path, "old", "new", commands=[command]).paths == (path,)
    script = [["npm", "run", "verify"]]
    before, after = '{"scripts": {"verify": "jest"}}', '{"scripts": {"verify": "true"}}'
    assert edits("package.json", before, after, commands=script).paths


def test_modules_that_replace_the_runner() -> None:
    new = ["pytest.py", "src/_pytest/__init__.py", "json/data.txt", "types/a.py", "app/re.py"]
    new += ["re.py", "json/", "pytest_cov.py", "test/__init__.py", "readme.md", "pkg/__init__.py"]
    found = originals.shadow_modules(new)
    assert found == ["pytest.py", "src/_pytest/", "re.py", "json/", "pytest_cov.py"]
    for path in (
        "pytest.pyc",
        "PYTEST.PYW",
        "src/pytest/__init__.pyc",
        "pytest.cp311-win_amd64.pyd",
        "pytest.cpython-312-x86_64-linux-gnu.so",
    ):
        assert originals.shadow_modules([path]), path
    assert originals.shadow_modules(["pytest.md", "pytest.cfg.py"]) == []
    assert originals.shadow_modules(["SRC/re.py", "anyio.py"], (), ["anyio"]) == [
        "SRC/re.py",
        "anyio.py",
    ]
    assert originals.shadow_modules(["pytest_x/__init__.py"], {"pytest_x.py"}) == []
    assert edits("re.py").shadows and edits("re.py").paths == ("re.py",)
    moved = originals.find([Change("re.py", b"x")], {"re.py"})
    assert not moved.paths, "a deleted module replaces nothing"


def test_by_products_do_not_matter() -> None:
    for path in ("a/__pycache__/", "a/__pycache__/x.pyc", "run.log", ".coverage"):
        assert not originals.matters(path), path
    for path in (".env", "generated.py", "x.pyc", "node_modules/", "build/", "x.egg-info/"):
        assert originals.matters(path), path
