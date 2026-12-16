"""``orchestra clean``: only our own leftovers of runs that finished long ago (audit C6)."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from pathlib import Path

import pytest

from orchestra import cleanup
from orchestra.cli import main
from orchestra.core.state import StateStore
from orchestra.service import STATE_FILE_NAME
from tests.unit.test_run import git, repo, run

__all__ = ["repo"]  # the fixture


def _age(store: StateStore, run_id: int, days: float) -> None:
    store._db.execute(
        "UPDATE runs SET finished_at = finished_at - ? WHERE id = ?", (days * 86400, run_id)
    )


def test_clean_removes_only_old_leftovers_of_finished_runs(tmp_path: Path, repo: Path) -> None:
    failed, store = run(tmp_path, repo, "auto", worker="stubborn", max_fixes=1, handoff=False)
    done, store2 = run(tmp_path / "second", repo, "auto")
    store2.close()
    root = tmp_path / "state" / "worktrees"
    assert failed.status == "failed" and Path(failed.worktree or "").is_dir()
    _age(store, failed.run_id or 0, 10)

    found = cleanup.find(store, root, older_than=timedelta(days=7))
    [item] = found.leftovers
    assert (item.run_id, item.branch) == (failed.run_id, failed.branch)
    assert Path(failed.worktree or "").is_dir(), "find changes nothing"

    asyncio.run(cleanup.apply(store, found))
    assert found.removed_worktrees == 1 and found.deleted_branches == 1 and not found.errors
    assert not Path(failed.worktree or "").exists()
    left = {line.strip(" *+") for line in git(repo, "branch", "--list", "orchestra/*").splitlines()}
    assert failed.branch not in left
    assert done.branch in left, "other runs untouched"
    assert store.events([failed.run_id or 0]) == []
    store.close()


def test_successful_branches_go_only_when_asked(tmp_path: Path, repo: Path) -> None:
    done, store = run(tmp_path, repo, "auto")
    _age(store, done.run_id or 0, 30)
    root = tmp_path / "state" / "worktrees"
    [kept] = cleanup.find(store, root, older_than=timedelta(days=7)).leftovers
    assert kept.branch is None and kept.worktree is not None, "the result may still be merged"
    [both] = cleanup.find(store, root, older_than=timedelta(days=7), branches=True).leftovers
    assert both.branch == done.branch
    store.close()


def test_paths_outside_our_folder_are_never_touched(tmp_path: Path, repo: Path) -> None:
    failed, store = run(tmp_path, repo, "auto", worker="stubborn", max_fixes=1, handoff=False)
    _age(store, failed.run_id or 0, 10)
    elsewhere = tmp_path / "user-project"
    elsewhere.mkdir()
    store.set_meta(failed.run_id or 0, "worktree", str(elsewhere))
    store.set_meta(failed.run_id or 0, "branch", "main")
    found = cleanup.find(store, tmp_path / "state" / "worktrees", older_than=timedelta(days=7))
    assert found.leftovers == [], "a foreign path or branch is not ours to delete"
    store.close()


def test_cli_clean(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with StateStore(tmp_path / "state" / STATE_FILE_NAME) as store:
        old = store.start_run("ask")
        store.add_event(old, "a line")
        store.finish_run(old, "done")
        _age(store, old, 10)
    assert main(["clean"]) == 0
    assert "nothing removed" in capsys.readouterr().out
    assert main(["clean", "--yes", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["applied"] and payload["pruned_events"] == 1
    assert main(["clean", "--older-than", "-1"]) != 0
