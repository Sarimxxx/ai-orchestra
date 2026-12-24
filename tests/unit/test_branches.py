"""A run's branch: diff and the guarded merge into the project (phase E, step E.4)."""

from __future__ import annotations

import asyncio
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from orchestra.application import branches
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    (root / "app.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    return root


@pytest.fixture
def store(tmp_path: Path) -> Iterator[StateStore]:
    with StateStore(tmp_path / "state.db") as opened:
        yield opened


def finished_run(store: StateStore, repo: Path, *, change: str = "x = 2\n") -> int:
    """A done run whose branch has one commit, as the engine leaves it."""
    base = git(repo, "rev-parse", "HEAD")
    run_id = store.start_run("run:fix")
    branch = f"orchestra/{run_id}-fix"
    git(repo, "switch", "-q", "-c", branch)
    (repo / "app.py").write_text(change, encoding="utf-8")
    git(repo, "commit", "-q", "-am", "agent work")
    sha = git(repo, "rev-parse", "--short", "HEAD")
    git(repo, "switch", "-q", "main")
    for key, value in {
        "repo": str(repo),
        "branch": branch,
        "base": base,
        "commit": sha,
        "proof": "tests",
        "proof.commit": git(repo, "rev-parse", branch),
        "task": "fix the value\nmore words",
    }.items():
        store.set_meta(run_id, key, value)
    store.finish_run(run_id, "done")
    return run_id


def agreed(store: StateStore, run_id: int) -> str:
    return store.meta(run_id)["proof.commit"]


def test_diff_shows_the_runs_committed_work(repo: Path, store: StateStore) -> None:
    run_id = finished_run(store, repo)
    found = asyncio.run(branches.diff(store, run_id))
    assert "+x = 2" in found.diff
    assert "app.py" in found.stat
    assert not found.truncated
    cut = asyncio.run(branches.diff(store, run_id, limit=10))
    assert cut.truncated
    assert len(cut.diff) == 10


def test_a_run_without_a_branch_has_no_diff(store: StateStore) -> None:
    run_id = store.start_run("ask")
    with pytest.raises(OrchestraError, match="has no branch"):
        asyncio.run(branches.diff(store, run_id))


def test_merge_into_the_agreed_branch(repo: Path, store: StateStore) -> None:
    run_id = finished_run(store, repo)
    target = asyncio.run(branches.merge_target(store, run_id))
    assert (target.into, target.clean) == ("main", True)
    sha = asyncio.run(branches.merge(store, run_id, into="main", head=agreed(store, run_id)))
    assert (repo / "app.py").read_text(encoding="utf-8") == "x = 2\n"
    assert git(repo, "rev-parse", "--short", "HEAD") == sha
    assert git(repo, "log", "-1", "--format=%s") == f"Merge orchestra run {run_id}: fix the value"
    assert store.meta(run_id)["merged"] == f"main@{sha}"
    with pytest.raises(OrchestraError, match="merged already"):
        asyncio.run(branches.merge_target(store, run_id))


def test_merge_refuses_a_dirty_checkout(repo: Path, store: StateStore) -> None:
    run_id = finished_run(store, repo)
    (repo / "notes.txt").write_text("mine\n", encoding="utf-8")
    assert not asyncio.run(branches.merge_target(store, run_id)).clean
    with pytest.raises(OrchestraError, match="uncommitted changes"):
        asyncio.run(branches.merge(store, run_id, into="main", head=agreed(store, run_id)))
    assert (repo / "app.py").read_text(encoding="utf-8") == "x = 1\n"


def test_merge_refuses_when_the_project_moved_to_another_branch(
    repo: Path, store: StateStore
) -> None:
    run_id = finished_run(store, repo)
    git(repo, "switch", "-q", "-c", "other")
    with pytest.raises(OrchestraError, match="on other now, not main"):
        asyncio.run(branches.merge(store, run_id, into="main", head=agreed(store, run_id)))


def test_merge_refuses_unfinished_or_missing_work(repo: Path, store: StateStore) -> None:
    run_id = finished_run(store, repo)
    store.set_meta(run_id, "commit", "")
    with pytest.raises(OrchestraError, match="has no commit"):
        asyncio.run(branches.merge_target(store, run_id))
    other = finished_run(store, repo, change="x = 3\n")
    git(repo, "branch", "-D", f"orchestra/{other}-fix")
    with pytest.raises(OrchestraError, match="no longer exists"):
        asyncio.run(branches.merge_target(store, other))
    with pytest.raises(OrchestraError, match="no longer exists"):
        asyncio.run(branches.diff(store, other))


def test_merge_refuses_a_detached_head_or_the_same_branch(repo: Path, store: StateStore) -> None:
    run_id = finished_run(store, repo)
    git(repo, "switch", "-q", "--detach")
    with pytest.raises(OrchestraError, match="detached HEAD"):
        asyncio.run(branches.merge_target(store, run_id))
    git(repo, "switch", "-q", f"orchestra/{run_id}-fix")
    with pytest.raises(OrchestraError, match="checked out itself"):
        asyncio.run(branches.merge_target(store, run_id))


def test_a_conflicting_merge_is_undone(repo: Path, store: StateStore) -> None:
    run_id = finished_run(store, repo)
    (repo / "app.py").write_text("x = 99\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "mine")
    with pytest.raises(OrchestraError, match="merge failed and was undone"):
        asyncio.run(branches.merge(store, run_id, into="main", head=agreed(store, run_id)))
    assert git(repo, "status", "--porcelain") == ""
    assert (repo / "app.py").read_text(encoding="utf-8") == "x = 99\n"
    assert "merged" not in store.meta(run_id)
