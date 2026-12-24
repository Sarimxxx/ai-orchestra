"""Locked tests: a reproduction cannot be weakened, and test and docs modes stay in scope."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra import guard, scope, workspace
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes.decisions import CallbackDecider
from orchestra.modes.run import RunEngine, RunReport
from orchestra.providers import Antigravity, Codex
from tests.unit.test_guard import person
from tests.unit.test_run import git, make, repo, settings

__all__ = ["repo"]

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
RED = [sys.executable, "-c", "raise SystemExit(1)"]


# ------------------------------------------------------------------------------ paths
@pytest.mark.parametrize(
    "path",
    [
        "tests/helpers/data.json",
        "Tests/x.py",
        "test_app.py",
        "pkg/app_test.go",
        "conftest.py",
        "web/app.spec.ts",
        "web/App.test.tsx",
        "web/__tests__/app.js",
        "src/test/java/Helper.java",
        "src/AppTest.java",
        "App.Tests/Program.cs",
        "spec/user_spec.rb",
    ],
)
def test_test_files(path: str) -> None:
    assert scope.is_test(path)


@pytest.mark.parametrize(
    "path",
    [
        "app.py",
        "latest.py",
        "src/Latest.java",
        "contest/app.py",
        "attest.go",
        "testing.md",
        "pytest.py",
        "pytest.ini",
        "package.json",
        "src/protest/app.py",
    ],
)
def test_not_test_files(path: str) -> None:
    assert not scope.is_test(path)


def test_documentation_files() -> None:
    for path in ("README.md", "LICENSE", "docs/img/a.png", "a/b/guide.rst", "CHANGES.txt"):
        assert scope.is_doc(path), path
    for path in (
        "app.py",
        "requirements.txt",
        "CMakeLists.txt",
        "robots.txt",
        "docs/conf.py",
        "docs/package.json",
        "docs/requirements.txt",
        "docs/dev-requirements.txt",
        "docs/requirements/base.txt",
        "docs/constraints.txt",
        "docs/CMakeLists.txt",
    ):
        assert not scope.is_doc(path), path


def test_the_scope_follows_from_the_steps() -> None:
    assert scope.of_steps(("tests", "verify", "review")) == {"tests"}
    assert scope.of_steps(("docs", "tests")) == {"docs", "tests"}
    assert scope.of_steps(("repro", "expect-fail", "implement")) == frozenset()
    assert scope.of_steps(("plan",)) == frozenset()


def test_files_outside_the_mode_block() -> None:
    changes = [guard.Change("app.py", b"a", b"b", 1), guard.Change("test_a.py", b"", b"b", 1)]
    [found] = guard.check(changes, allowed=frozenset({"tests"}))
    assert (found.rule, found.path, found.blocks) == ("outside-mode", "app.py", True)
    assert guard.check(changes) == []


# --------------------------------------------------------------------- putting it back
def _locked(tmp_path: Path, repo: Path) -> tuple[workspace.Workspace, str]:
    space = asyncio.run(workspace.create_workspace(repo, tmp_path / "w", 1, "t"))
    (space.path / "tests").mkdir()
    (space.path / "tests" / "test_a.py").write_bytes(b"assert False\n")
    return space, asyncio.run(workspace.workspace_tree(space))


def test_put_back_does_not_trust_the_index(tmp_path: Path, repo: Path) -> None:
    space, tree = _locked(tmp_path, repo)
    git(space.path, "update-index", "--assume-unchanged", "tests/test_a.py")
    test = space.path / "tests" / "test_a.py"
    test.write_bytes(b"assert True \n")
    asyncio.run(workspace.put_back(space, tree, ["tests/test_a.py"]))
    assert test.read_text("utf-8") == "assert False\n"


def test_put_back_a_deleted_folder(tmp_path: Path, repo: Path) -> None:
    space, tree = _locked(tmp_path, repo)
    test = space.path / "tests" / "test_a.py"
    test.unlink()
    test.parent.rmdir()
    asyncio.run(workspace.put_back(space, tree, ["tests/test_a.py"]))
    assert test.is_file()


def _link(link: Path, target: Path) -> None:
    if sys.platform == "win32":  # a junction needs no special right
        command = ["cmd", "/c", "mklink", "/J", str(link), str(target)]
        subprocess.run(command, check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("inside", [False, True])
def test_a_folder_in_place_of_a_file_is_never_emptied(
    tmp_path: Path, repo: Path, inside: bool
) -> None:
    space, tree = _locked(tmp_path, repo)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "mine.txt").write_text("mine", encoding="utf-8")
    test = space.path / "tests" / "test_a.py"
    test.unlink()
    if inside or sys.platform != "win32":  # a symlink itself is safe: git removes only it
        test.mkdir()
        _link(test / "deep", outside)
    else:
        _link(test, outside)
    for work in (
        workspace.put_back(space, tree, ["tests/test_a.py"]),
        workspace.undo(space, ["tests/test_a.py"]),
    ):
        with pytest.raises(OrchestraError, match=r"in the place of the file tests/test_a\.py"):
            asyncio.run(work)
    assert (outside / "mine.txt").read_text("utf-8") == "mine"


def test_nothing_goes_through_a_link_out_of_the_worktree(tmp_path: Path, repo: Path) -> None:
    space, tree = _locked(tmp_path, repo)
    shutil.rmtree(space.path / "tests")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "test_a.py").write_text("mine", encoding="utf-8")
    (outside / "other.py").write_text("mine", encoding="utf-8")
    _link(space.path / "tests", outside)
    for work in (
        workspace.put_back(space, tree, ["tests/test_a.py"]),
        workspace.undo(space, ["tests/test_a.py", "tests/other.py"]),
    ):
        with pytest.raises(OrchestraError, match="folder tests leads out of the worktree"):
            asyncio.run(work)
    now = asyncio.run(workspace.workspace_tree(space))
    if sys.platform == "win32":  # git reads through a junction; a symlink is stored as one
        with pytest.raises(OrchestraError, match="leads out of the worktree"):
            asyncio.run(workspace.tree_changes(space, now))
    else:
        assert [c.path for c in asyncio.run(workspace.tree_changes(space, now))] == ["tests"]
    assert {p.name: p.read_text("utf-8") for p in outside.iterdir()} == {
        "test_a.py": "mine",
        "other.py": "mine",
    }


# ----------------------------------------------------------------------------- engine
def go(
    tmp_path: Path, repo: Path, mode: str, worker: str, decider: Any = None, **verify: Any
) -> tuple[RunReport, StateStore, RunEngine]:
    providers: Any = {"codex": make(Codex, worker), "antigravity": make(Antigravity)}
    store = StateStore(tmp_path / "s.sqlite3")
    chosen = settings(tmp_path, **{"commands": [PYTEST], "handoff": False, **verify})
    engine = RunEngine(chosen, providers, store, decider=decider)
    try:
        return asyncio.run(engine.run(mode, "make f return 2", repo)), store, engine
    except BaseException:
        store.close()
        raise


def log(store: StateStore, report: RunReport) -> str:
    return "\n".join(event.line for event in store.events([report.run_id or 0]))


def green(repo: Path) -> None:
    (repo / "app.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    git(repo, "commit", "-qam", "green")


def test_a_weakened_reproduction_is_put_back(tmp_path: Path, repo: Path) -> None:
    report, store, _ = go(tmp_path, repo, "fix", "weaken")
    with store:
        assert report.status == "done", report.notes
        assert [s.kind for s in report.steps][-1] == "repair-1", "the first version was wrong"
        assert "locked test put back: test_repro.py" in log(store, report)
    assert "assert app.f() == 2" in git(repo, "show", f"{report.branch}:test_repro.py")
    prompts = (Path(report.worktree or "") / "prompts.log").read_text(encoding="utf-8")
    assert "BEGIN-DATA LOCKED-FILES" in prompts


def test_only_weakening_the_test_is_no_work(tmp_path: Path, repo: Path) -> None:
    report, store, _ = go(tmp_path, repo, "fix", "weaken-only")
    store.close()
    assert report.status == "failed" and report.commit is None
    assert "changed no file" in report.steps[-1].detail


def test_the_lock_survives_a_resume(tmp_path: Path, repo: Path) -> None:
    report, store, engine = go(tmp_path, repo, "fix", "weaken", max_fixes=0)
    with store:
        assert report.status == "failed"
        test = Path(report.worktree or "") / "test_repro.py"
        test.write_text("def test_f():\n    pass\n", encoding="utf-8")
        again = asyncio.run(engine.resume(report.run_id or 0))
        assert again.status == "failed", "the original test still fails"
        assert "app.f() == 2" in test.read_text(encoding="utf-8")


def test_a_reproduction_runs_against_the_old_code(tmp_path: Path, repo: Path) -> None:
    report, store, _ = go(tmp_path, repo, "fix", "repro-and-code")
    with store:
        assert report.status == "done", report.notes
        assert "undone, not part of the test: app.py, helper.py" in log(store, report)
    files = git(repo, "show", "--name-only", "--format=", report.branch or "").split()
    assert files == ["app.py", "test_repro.py"]


def test_a_reproduction_inside_the_code_needs_a_yes(tmp_path: Path, repo: Path) -> None:
    command = [sys.executable, "-c", "import app, sys; sys.exit(app.f() != 2)"]
    report, store, engine = go(tmp_path, repo, "fix", "repro-in-code", commands=[command])
    with store:
        assert report.held and report.commit is None
        assert report.risks == ["the reproduction may have been changed after it failed: app.py"]
        engine.decider = person(True)[0]
        again = asyncio.run(engine.resume(report.run_id or 0))
        assert again.status == "done" and again.commit, again.notes


@pytest.mark.parametrize("mode", ["test", "docs"])
def test_modes_stay_in_their_scope(tmp_path: Path, repo: Path, mode: str) -> None:
    green(repo)
    report, store, engine = go(tmp_path, repo, mode, "stray")
    with store:
        assert report.held and report.commit is None
        assert report.risks == ["this mode does not change such files: app.py"]
        engine.decider = person(True)[0]
        again = asyncio.run(engine.resume(report.run_id or 0))
        assert again.status == "done" and again.commit, again.notes


def test_docs_mode_runs_the_checks(tmp_path: Path, repo: Path) -> None:
    green(repo)
    command = [sys.executable, "-c", "import app, sys; sys.exit(app.f() != 2)"]
    report, store, _ = go(tmp_path, repo, "docs", "solve", commands=[command])
    store.close()
    assert [s.kind for s in report.steps] == ["docs", "verify", "review"]
    assert report.proof == "tests+review"


def test_docs_mode_does_not_repair_what_was_red_before(tmp_path: Path, repo: Path) -> None:
    report, store, _ = go(tmp_path, repo, "docs", "solve", commands=[RED])
    store.close()
    assert report.status == "done", report.notes
    assert [s.kind for s in report.steps] == ["docs", "verify", "review"], "no repair rounds"
    assert report.proof == "review"
    assert any("fail without this change too" in note for note in report.notes)
    assert [p.name for p in (tmp_path / "state" / "worktrees").iterdir()] == ["run-1"]
    assert git(repo, "worktree", "list").count("\n") == 1, "the copy of the base is gone"


def test_docs_mode_repairs_what_it_broke(tmp_path: Path, repo: Path) -> None:
    command = [sys.executable, "-c", "import os, sys; sys.exit(os.path.exists('NOTES.md'))"]
    decider = CallbackDecider()
    report, store, _ = go(tmp_path, repo, "docs", "solve", decider, commands=[command], max_fixes=1)
    store.close()
    assert report.status == "failed" and report.commit is None
    assert "repair-1" in [s.kind for s in report.steps]
    prompts = (Path(report.worktree or "") / "prompts.log").read_text(encoding="utf-8")
    assert "Implement the task" not in prompts, "a repair in docs mode writes documentation"
