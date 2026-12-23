"""Watching runs from a window or an MCP client: snapshot, event pages, history, cancel.

Everything reads the shared SQLite state, so a run started by another process (the
CLI in another terminal) looks the same as one started here. Each call takes a
:class:`~orchestra.core.state.StateStore`; a host opens one per thread
(``service.open_store``), because a SQLite connection belongs to the thread that made it.

Text in steps and events was partly written by agents: show it as plain text (never as
HTML or terminal codes); the CLI cleans it with ``core/terminal``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from orchestra import history, runctl
from orchestra.core import owner
from orchestra.core.state import (
    CANCEL_KEY,
    OWNER_PID,
    OWNER_STARTED,
    PARENT_KEY,
    RunEvent,
    RunSummary,
    StateStore,
)

#: The most events one page returns.
MAX_PAGE = 1000
#: The one status that still changes; every other status of a run is final.
RUNNING = "running"


@dataclass(frozen=True, slots=True)
class StepState:
    index: int
    kind: str
    status: str
    detail: str


@dataclass(frozen=True, slots=True)
class RunSnapshot:
    """A run as it is now: what a run card shows."""

    run_id: int
    mode: str
    status: str
    created_at: datetime
    finished_at: datetime | None
    #: The race or escalation this run belongs to.
    parent: int | None
    #: Runs started for this one (racers, rungs), in id order.
    children: tuple[int, ...]
    steps: tuple[StepState, ...]
    branch: str | None
    worktree: str | None
    commit: str | None
    cancel_requested: bool

    @property
    def final(self) -> bool:
        return self.status != RUNNING


@dataclass(frozen=True, slots=True)
class EventPage:
    """Progress lines of a run and its children after a cursor.

    ``status`` is read *before* the events. A run writes all its lines before its final
    status, so once a page has a final ``status`` and ``more`` is false, the log is
    complete and the caller can stop asking."""

    events: tuple[RunEvent, ...]
    #: Pass it as ``after`` for the next page (unchanged when no event was new).
    cursor: int
    more: bool
    status: str

    @property
    def complete(self) -> bool:
        return self.status != RUNNING and not self.more


def _optional_int(value: str | None) -> int | None:
    return int(value) if value is not None and value.isdigit() else None


def snapshot(store: StateStore, run_id: int) -> RunSnapshot:
    """Raises ``KeyError`` for an unknown run."""
    summary = store.get_run(run_id)
    meta = store.meta(run_id)
    return RunSnapshot(
        run_id=run_id,
        mode=summary.mode,
        status=summary.status,
        created_at=summary.created_at,
        finished_at=summary.finished_at,
        parent=_optional_int(meta.get(PARENT_KEY)),
        children=tuple(store.children(run_id)),
        steps=tuple(StepState(*step) for step in store.steps(run_id)),
        branch=meta.get("branch") or None,
        worktree=meta.get("worktree") or None,
        commit=meta.get("commit") or None,
        cancel_requested=CANCEL_KEY in meta,
    )


def events_since(store: StateStore, run_id: int, *, after: int = 0, limit: int = 200) -> EventPage:
    """The next page of ``run_id``'s log (its children included), oldest first.

    ``limit`` is kept between 1 and :data:`MAX_PAGE`. Raises ``KeyError`` for an unknown
    run."""
    size = max(1, min(limit, MAX_PAGE))
    status = store.run_status(run_id)  # first: see EventPage
    found = store.events(runctl.family(store, run_id), after=after, limit=size + 1)
    page = tuple(found[:size])
    cursor = page[-1].id if page else after
    return EventPage(page, cursor, more=len(found) > size, status=status)


def recent(
    store: StateStore, *, limit: int = 20, mode: str | None = None
) -> list[tuple[RunSummary, history.RunCost]]:
    """Newest runs first with their estimated cost (``orchestra history``)."""
    return history.recent(store, limit=limit, mode=mode)


def request_cancel(store: StateStore, run_id: int) -> str:
    """Ask a running run (and the runs started for it) to stop, and return at once.

    The run's own process sees the flag within a second, stops its agents and marks
    the run ``cancelled``; watch for that with :func:`snapshot` or :func:`events_since`.
    Unlike ``orchestra cancel`` this never waits and never kills a process, so a host
    cannot take down another process's runs. Returns the status the run had."""
    status = store.run_status(run_id)
    if status == RUNNING:
        store.request_cancel(run_id)
    return status


def reap_dead(store: StateStore, run_id: int) -> bool:
    """Mark a running run (and its children) ``cancelled`` if its owner process is gone.

    Returns ``True`` only when it changed state. Leaves alive owners, finished runs and
    owners without a start token (where PID reuse cannot be ruled out) untouched. Raises
    ``KeyError`` for an unknown run."""
    if store.run_status(run_id) != RUNNING:
        return False
    meta = store.meta(run_id)
    raw_pid = meta.get(OWNER_PID, "")
    token = meta.get(OWNER_STARTED)
    if not raw_pid.isdigit() or token is None:
        return False
    if owner.alive(int(raw_pid), token):
        return False
    note = f"cancelled: owner process {raw_pid} is no longer running"
    for member in runctl.family(store, run_id):
        if store.run_status(member) == RUNNING:
            store.mark_cancelled(member)
            store.add_event(member, note)
    return True
