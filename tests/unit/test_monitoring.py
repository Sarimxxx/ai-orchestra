"""Watching runs for a window or an MCP client (A.4 step 4)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from orchestra.application import monitoring
from orchestra.core.state import CANCEL_KEY, OWNER_STARTED, PARENT_KEY, StateStore
from tests.unit.test_run import repo, run

__all__ = ["repo"]  # the fixture


def _store(tmp_path: Path) -> StateStore:
    return StateStore(tmp_path / "state.sqlite3")


def _family(store: StateStore) -> tuple[int, int, int]:
    parent = store.start_run("race:fix")
    first, second = store.start_run("run:fix"), store.start_run("run:fix")
    for child in (first, second):
        store.set_meta(child, PARENT_KEY, str(parent))
    return parent, first, second


def test_snapshot_shows_steps_children_and_where_the_work_is(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        parent, first, second = _family(store)
        store.set_step(first, 0, "plan", "done", "3 steps")
        store.set_step(first, 1, "implement", "running")
        for key, value in (("branch", "orchestra/x"), ("worktree", "C:/wt/x")):
            store.set_meta(first, key, value)
        top = monitoring.snapshot(store, parent)
        child = monitoring.snapshot(store, first)
    assert top.children == (first, second) and top.parent is None
    assert top.mode == "race:fix" and not top.final
    assert child.parent == parent and child.children == ()
    assert [(s.kind, s.status) for s in child.steps] == [("plan", "done"), ("implement", "running")]
    assert child.steps[0].detail == "3 steps"
    assert (child.branch, child.worktree, child.commit) == ("orchestra/x", "C:/wt/x", None)
    assert not child.cancel_requested


def test_event_pages_follow_a_cursor_across_the_family(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        parent, first, second = _family(store)
        for index, run_id in enumerate((parent, first, second, first, parent)):
            store.add_event(run_id, f"line {index}")
        page = monitoring.events_since(store, parent, limit=2)
        assert [e.line for e in page.events] == ["line 0", "line 1"]
        assert page.more and not page.complete and page.status == "running"
        page = monitoring.events_since(store, parent, after=page.cursor, limit=2)
        assert [e.line for e in page.events] == ["line 2", "line 3"] and page.more
        page = monitoring.events_since(store, parent, after=page.cursor, limit=2)
        assert [e.line for e in page.events] == ["line 4"] and not page.more
        assert not page.complete  # still running: more lines may come
        store.finish_run(parent, "done")
        last = monitoring.events_since(store, parent, after=page.cursor)
        assert last.events == () and last.cursor == page.cursor and last.complete
        only_child = monitoring.events_since(store, first)
        assert [e.run_id for e in only_child.events] == [first, first]


def test_page_size_is_kept_in_bounds(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        run_id = store.start_run("run:fix")
        for index in range(3):
            store.add_event(run_id, str(index))
        assert len(monitoring.events_since(store, run_id, limit=0).events) == 1
        assert len(monitoring.events_since(store, run_id, limit=10**9).events) == 3
        with pytest.raises(KeyError):
            monitoring.events_since(store, 999)
        with pytest.raises(KeyError):
            monitoring.snapshot(store, 999)


def test_request_cancel_only_asks_and_returns_at_once(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        running, finished = store.start_run("run:fix"), store.start_run("run:fix")
        store.finish_run(finished, "done")
        assert monitoring.request_cancel(store, running) == "running"
        assert monitoring.request_cancel(store, finished) == "done"
        assert CANCEL_KEY in store.meta(running)
        assert CANCEL_KEY not in store.meta(finished)
        assert store.run_status(running) == "running"  # the run's own process stops it
        assert monitoring.snapshot(store, running).cancel_requested
        with pytest.raises(KeyError):
            monitoring.request_cancel(store, 999)


def test_a_finished_run_reads_complete(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "auto")
    run_id = report.run_id or 0
    shot = monitoring.snapshot(store, run_id)
    assert shot.final and shot.status == "done"
    assert shot.branch == report.branch and shot.commit == report.commit
    assert all(step.status == "done" for step in shot.steps)
    page = monitoring.events_since(store, run_id, limit=monitoring.MAX_PAGE)
    assert page.complete and page.events[-1].line.startswith("[")
    assert [row[0].id for row in monitoring.recent(store, limit=5)] == [run_id]
    store.close()


def test_reap_dead_handles_alive_finished_and_missing_token(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        alive_id = store.start_run("council")
        done_id = store.start_run("council")
        store.finish_run(done_id, "done")
        no_token_id = store.start_run("council")
        store._db.execute(
            "DELETE FROM run_meta WHERE run_id = ? AND key = ?", (no_token_id, OWNER_STARTED)
        )
        assert not monitoring.reap_dead(store, alive_id)
        assert not monitoring.reap_dead(store, done_id)
        assert not monitoring.reap_dead(store, no_token_id)
        assert store.run_status(alive_id) == "running"
        assert store.run_status(done_id) == "done"
        assert store.run_status(no_token_id) == "running"
        with pytest.raises(KeyError):
            monitoring.reap_dead(store, 999)


def test_reap_dead_cancels_run_and_children_of_dead_process(tmp_path: Path) -> None:
    db = tmp_path / "state.sqlite3"
    script = (
        "import sys; from pathlib import Path;"
        "from orchestra.core.state import PARENT_KEY, StateStore;"
        "s = StateStore(Path(sys.argv[1]));"
        "p = s.start_run('council');"
        "c = s.start_run('review');"
        "s.set_meta(c, PARENT_KEY, str(p));"
        "s.set_step(p, 0, 'run', 'running');"
        "print(f'{p},{c}');"
        "s.close()"
    )
    out = subprocess.run(
        [sys.executable, "-c", script, str(db)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()
    parent_id, child_id = (int(part) for part in out.split(","))
    with StateStore(db) as store:
        assert monitoring.reap_dead(store, parent_id)
        assert store.run_status(parent_id) == "cancelled"
        assert store.run_status(child_id) == "cancelled"
        assert [s[2] for s in store.steps(parent_id)] == ["cancelled"]
        assert any("no longer running" in e.line for e in store.events([parent_id]))
        assert any("no longer running" in e.line for e in store.events([child_id]))
        assert not monitoring.reap_dead(store, parent_id)
