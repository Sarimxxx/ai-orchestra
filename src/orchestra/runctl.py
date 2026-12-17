"""``orchestra logs`` and ``orchestra cancel``: watch and stop a run from another terminal.

A run writes its progress lines to ``run_events`` and records its owner process (PID
and start time). ``cancel`` first asks: it sets a flag the running engine checks every
second, and the engine stops the agent (its process tree dies with the Job Object) and
marks the run ``cancelled``. Only if the run does not stop in time is its owner process
killed, and only if PID *and* start time still match, so a reused PID is never hit.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from orchestra.core import owner, progress
from orchestra.core.state import OWNER_HOST, OWNER_PID, OWNER_STARTED, RunEvent, StateStore

#: Seconds ``cancel`` waits for the run to stop on its own before forcing it.
DEFAULT_WAIT_S = 15.0
POLL_S = 0.5


@dataclass(frozen=True)
class CancelOutcome:
    run_id: int
    status: str  # the run's status afterwards
    #: finished (nothing to do) | stopped (the run stopped itself) | stale (its process
    #: was already gone) | forced (its process was killed) | timeout (still running)
    how: str
    detail: str = ""


def _owner(store: StateStore, run_id: int) -> tuple[int | None, str | None]:
    meta = store.meta(run_id)
    pid = meta.get(OWNER_PID, "")
    return (int(pid) if pid.isdigit() else None), meta.get(OWNER_STARTED)


def _mark(store: StateStore, run_ids: list[int]) -> None:
    for run_id in dict.fromkeys(run_ids):
        if store.run_status(run_id) == "running":
            store.mark_cancelled(run_id)


def cancel(
    store: StateStore,
    run_id: int,
    *,
    wait_s: float = DEFAULT_WAIT_S,
    poll_s: float = POLL_S,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    force: bool = False,
) -> CancelOutcome:
    """Stop ``run_id`` (and the runs started for it). Raises ``KeyError`` if unknown.

    The forced stop kills the owner process; while that process also works on other
    runs (a batch), it happens only with ``force`` (audit R9), and never when the owner
    is a long-lived host such as the window or the MCP server (audit K8)."""
    status = store.run_status(run_id)
    if status != "running":
        return CancelOutcome(run_id, status, "finished", f"run {run_id} is already {status}")
    pid, token = _owner(store, run_id)
    runs = family(store, run_id)
    store.request_cancel(run_id)
    if pid is None or token is None or owner.alive(pid, token):
        deadline = clock() + wait_s
        while clock() < deadline:
            status = store.run_status(run_id)
            if status != "running":
                return CancelOutcome(run_id, status, "stopped")
            sleep(poll_s)
    return _force(store, run_id, runs, pid=pid, token=token, wait_s=wait_s, force=force)


def _force(
    store: StateStore,
    run_id: int,
    runs: list[int],
    *,
    pid: int | None,
    token: str | None,
    wait_s: float,
    force: bool,
) -> CancelOutcome:
    """The run did not stop itself: its process is gone, or it is killed now."""
    if pid is None:  # a run from before owners were recorded: nobody watches its flag
        _mark(store, runs)
        return CancelOutcome(run_id, "cancelled", "stale", "no owner process recorded")
    if token is None:
        return CancelOutcome(
            run_id, "running", "timeout", f"process {pid} cannot be verified; stop it yourself"
        )
    if spared := _spared(store, run_id, runs, pid, token, force=force):
        return spared
    if owner.kill(pid, token):
        # every run of that process died with it (a batch shares one process)
        _mark(store, [*runs, *store.running_owned_by(pid, token)])
        return CancelOutcome(
            run_id,
            "cancelled",
            "forced",
            f"process {pid} did not stop in {wait_s:g}s and was killed",
        )
    if owner.alive(pid, token):
        return CancelOutcome(run_id, "running", "timeout", f"could not stop process {pid}")
    _mark(store, runs)
    return CancelOutcome(run_id, "cancelled", "stale", f"its process {pid} was already gone")


def _spared(
    store: StateStore, run_id: int, runs: list[int], pid: int, token: str, *, force: bool
) -> CancelOutcome | None:
    """Why the live owner must not be killed, or ``None`` when it may be."""
    if not owner.alive(pid, token):
        return None
    if store.meta(run_id).get(OWNER_HOST) == "1":
        # a window or MCP server: killing it would end its other work as well
        return CancelOutcome(
            run_id,
            "running",
            "timeout",
            f"process {pid} is a window or MCP server; it was asked to stop this run and "
            "will do so itself (it is never killed: close it to stop all its work)",
        )
    others = [r for r in store.running_owned_by(pid, token) if r not in runs]
    if others and not force:
        listed = ", ".join(map(str, others))
        return CancelOutcome(
            run_id,
            "running",
            "timeout",
            f"process {pid} also runs {listed}; it was asked to stop this run only "
            "(--force kills the whole process)",
        )
    return None


def family(store: StateStore, run_id: int) -> list[int]:
    """The run and the runs started for it (racers, rungs), in id order."""
    return [run_id, *store.children(run_id)]


def render(event: RunEvent, root: int) -> str:
    """One log line; lines from a child run carry its id. Cleaned: agents wrote some."""
    stamp = f"{event.at.astimezone():%H:%M:%S}"
    tag = "" if event.run_id == root else f"[run {event.run_id}] "
    return f"{stamp} {tag}{progress.clean(event.line, 300)}"


def follow(
    store: StateStore,
    run_id: int,
    write: Callable[[str], None],
    *,
    keep_going: bool = True,
    poll_s: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Write the run's log; with ``keep_going``, new lines until the run ends.

    Returns the run's final (or current) status. Raises ``KeyError`` if unknown."""
    status = store.run_status(run_id)
    last = 0
    while True:
        for event in store.events(family(store, run_id), after=last):
            write(render(event, run_id))
            last = event.id
        if not keep_going or status != "running":
            return status
        sleep(poll_s)
        status = store.run_status(run_id)
