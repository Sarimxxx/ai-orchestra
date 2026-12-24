"""The MCP tools as plain async functions: arguments in, JSON-ready dicts out.

Each one resolves the folder, loads that project's settings and calls the same
application layer as the CLI and the window. Errors are :class:`OrchestraError`; the
server turns them into tool errors the calling model can read. Agent text is cleaned
by :mod:`orchestra.gui.views` (no escapes or control characters).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Callable, Coroutine, Mapping
from pathlib import Path
from typing import Any, Literal, TypeVar

from orchestra import autoroute, roles, service
from orchestra.application import branches, monitoring, queries
from orchestra.application import runs as app_runs
from orchestra.application import status as app_status
from orchestra.application.projects import Project
from orchestra.application.runs import refuse_inside_run, refuse_nested
from orchestra.core import progress
from orchestra.core.config import Settings, Strategy, Tier
from orchestra.core.errors import OrchestraError
from orchestra.core.state import RunSummary, StateStore
from orchestra.gui import views
from orchestra.history import RunCost

Json = dict[str, Any]
RouteRole = Literal["planner", "worker", "critic", "scout", "synthesizer", "member"]
T = TypeVar("T")

#: The largest council a tool call may ask for (each member is one agent call).
MAX_COUNCIL = 5
#: The most runs ``history`` returns in one call.
MAX_HISTORY = 100
#: How many of all runs ``history`` looks through for those of the project.
_HISTORY_DEPTH = 500
#: ``run_meta`` keys storing the finished MCP payload or error text.
RESULT_META_KEY = "mcp.result"
ERROR_META_KEY = "mcp.error"


class Workspace:
    """Where the server was started and with which profile: the default folder."""

    def __init__(
        self, root: Path, profile: str | None = None, *, cancel_poll_s: float = 0.5
    ) -> None:
        self.root = root.resolve()
        self.profile = profile
        self.cancel_poll_s = cancel_poll_s
        self._jobs: dict[int, tuple[asyncio.Task[None], Path]] = {}
        self._stores: set[Path] = set()
        #: Runs that this session started, in whatever folder.
        self.started: set[int] = set()

    def project(self, cwd: str | None) -> Project:
        """The folder a tool works in: ``cwd`` (absolute, or relative to the server's
        folder) or the server's folder. It must exist and be a folder."""
        folder = self.root if not cwd or not cwd.strip() else (self.root / cwd.strip())
        folder = folder.resolve()
        if not folder.is_dir():
            raise OrchestraError(f"not a folder: {folder}")
        return Project.at(folder, profile=self.profile)

    def settings(self, project: Project, strategy: Strategy | None) -> Settings:
        overrides = {"routing": {"strategy": strategy}} if strategy else None
        return project.settings(overrides)

    def track(self, run_id: int, state_path: Path, task: asyncio.Task[None]) -> None:
        """Track a background task so closing the session cancels it cleanly."""
        self._stores.add(state_path)
        self.started.add(run_id)
        self._jobs[run_id] = (task, state_path)

        def _done(_finished: asyncio.Task[None]) -> None:
            self._jobs.pop(run_id, None)

        task.add_done_callback(_done)

    async def close(self, timeout: float = 5.0) -> None:
        """Cancel every running background job and mark leftovers cancelled."""
        tasks = [task for task, _ in list(self._jobs.values())]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)
        self.cancel_leftovers()

    def cancel_leftovers(self) -> None:
        """Mark any still-running run started by this process as ``cancelled``."""
        for path in list(self._stores):
            if not path.is_file():
                continue
            with contextlib.suppress(Exception), StateStore(path) as store:
                for run_id in store.running_here():
                    store.mark_cancelled(run_id)
                    store.add_event(run_id, "cancelled: server closed")


def _agents_allowed(settings: Settings, command: str) -> Settings:
    """Refuse before any agent starts when an agent ai-orchestra launched is calling."""
    refuse_nested(command)
    with service.open_store(settings) as store:
        refuse_inside_run(store, command)
    return settings


def _drop_type(payload: Json) -> Json:
    payload.pop("type", None)
    return payload


async def ask(
    space: Workspace,
    prompt: str,
    *,
    cwd: str | None = None,
    tier: Tier | None = None,
    strategy: Strategy | None = None,
) -> Json:
    project = space.project(cwd)
    found = await queries.ask(
        _agents_allowed(space.settings(project, strategy), "ask"),
        prompt,
        project.root,
        tier=tier,
        strategy=strategy,
    )
    payload = _drop_type(views.answer(found))
    if not found.result.ok:
        raise OrchestraError(payload["error"] or "no agent answered")
    return payload


async def council(
    space: Workspace,
    question: str,
    *,
    cwd: str | None = None,
    size: int = 3,
    strategy: Strategy | None = None,
) -> Json:
    if not 2 <= size <= MAX_COUNCIL:
        raise OrchestraError(f"size must be between 2 and {MAX_COUNCIL}")
    project = space.project(cwd)
    result = await queries.council(
        _agents_allowed(space.settings(project, strategy), "council"),
        question,
        project.root,
        size=size,
        strategy=strategy,
    )
    payload = _drop_type(views.council(result))
    if not payload["ok"]:
        raise OrchestraError("no council member answered")
    return payload


async def review(
    space: Workspace,
    *,
    cwd: str | None = None,
    base: str | None = None,
    strategy: Strategy | None = None,
) -> Json:
    project = space.project(cwd)
    outcome = await queries.review(
        _agents_allowed(space.settings(project, strategy), "review"),
        project.root,
        base=base or None,
        strategy=strategy,
    )
    payload = _drop_type(views.review(outcome))
    if not payload["ok"]:
        raise OrchestraError("no critic returned a review")
    return payload


async def status(space: Workspace, *, cwd: str | None = None) -> Json:
    project = space.project(cwd)
    rows = await app_status.pools(space.settings(project, None))
    return {"pools": [views.pool(row) for row in rows]}


async def route(
    space: Workspace,
    *,
    role: RouteRole = "worker",
    tier: Tier | None = None,
    author: str | None = None,
    cwd: str | None = None,
    strategy: Strategy | None = None,
) -> Json:
    project = space.project(cwd)
    settings = space.settings(project, strategy)
    exclude = {roles.parse_role(author).vendor} if author else set()
    providers = service.build_providers(settings)
    with service.open_store(settings) as store:
        router = await autoroute.make_router(settings, providers, store, strategy)
        decision = router.decide(role, tier, exclude_vendors=exclude)
    return {
        "role": decision.role_name,
        "tier": decision.tier,
        "strategy": decision.strategy,
        "explicit": decision.explicit,
        "chosen": str(decision.chosen.role) if decision.chosen else None,
        "ranked": [
            {
                "role": str(item.role),
                "pool": item.pool,
                "state": item.state,
                "score": round(item.score, 3),
                "reasons": [views.text(reason) for reason in item.reasons],
            }
            for item in decision.ranked
        ],
        "excluded": [
            {"role": str(spec), "reason": views.text(why)} for spec, why in decision.excluded
        ],
    }


async def _watch_cancel(store: StateStore, run_id: int, poll_s: float) -> None:
    """Return once ``cancel_requested`` is set for ``run_id`` or its parent."""
    while not store.cancel_requested(run_id):
        await asyncio.sleep(poll_s)


def _save_failure(store: StateStore, run_id: int, message: str) -> None:
    cleaned = views.text(message)
    store.set_meta(run_id, ERROR_META_KEY, cleaned)
    store.finish_run(run_id, "failed")
    store.add_event(run_id, f"failed: {cleaned}")


async def _close_failed(settings: Settings, run_id: int, message: str) -> None:
    """End a run whose own connection failed (a locked database): try again on new ones."""
    for pause in (0.0, 1.0, 5.0):
        await asyncio.sleep(pause)
        with contextlib.suppress(Exception), service.open_store(settings) as store:
            if store.run_status(run_id) == monitoring.RUNNING:
                _save_failure(store, run_id, message)
            return


def _mark_cancelled(store: StateStore, run_id: int, reason: str) -> None:
    if store.run_status(run_id) == monitoring.RUNNING:
        store.mark_cancelled(run_id)
        store.add_event(run_id, reason)


async def _run_background(
    space: Workspace,
    settings: Settings,
    run_id: int,
    *,
    mode: str,
    work: Callable[[StateStore], Coroutine[Any, Any, T]],
    format_result: Callable[[T], tuple[Json, str | None]],
) -> None:
    """Drive one detached council or review run, keeping SQLite status accurate."""
    with service.open_store(settings) as store:

        def log_step(who: str, text: str) -> None:
            with contextlib.suppress(Exception):
                store.add_event(run_id, f"{who}: {progress.clean(text)}")

        work_task: asyncio.Task[T] | None = None
        watcher: asyncio.Task[None] | None = None
        try:
            with progress.reporting(log_step):
                work_task = asyncio.create_task(work(store))
            watcher = asyncio.create_task(_watch_cancel(store, run_id, space.cancel_poll_s))
            done, _ = await asyncio.wait({work_task, watcher}, return_when=asyncio.FIRST_COMPLETED)
            if watcher in done and work_task not in done:
                work_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await work_task
                _mark_cancelled(store, run_id, "cancelled")
                return
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher
            try:
                outcome = work_task.result()
            except OrchestraError as exc:
                _save_failure(store, run_id, str(exc))
                return
            except Exception as exc:
                _save_failure(store, run_id, f"{type(exc).__name__}: {exc}")
                return
            payload, failure = format_result(outcome)
            store.set_meta(run_id, RESULT_META_KEY, json.dumps(payload, ensure_ascii=False))
            if failure is None:
                store.finish_run(run_id, "done")
                store.add_event(run_id, f"{mode} finished")
            else:
                _save_failure(store, run_id, failure)
        except asyncio.CancelledError:
            _mark_cancelled(store, run_id, "cancelled: client session closed")
            raise
        except Exception as exc:  # the result could not be saved: say so instead of "running"
            await _close_failed(settings, run_id, f"{type(exc).__name__}: {exc}")
        finally:
            for pending in (watcher, work_task):
                if pending is not None and not pending.done():
                    pending.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await pending


def _format_council(result: Any) -> tuple[Json, str | None]:
    payload = _drop_type(views.council(result))
    return payload, None if payload["ok"] else "no council member answered"


def _format_review(outcome: Any) -> tuple[Json, str | None]:
    payload = _drop_type(views.review(outcome))
    return payload, None if payload["ok"] else "no critic returned a review"


def _start_job(
    space: Workspace,
    settings: Settings,
    run_id: int,
    *,
    state_path: Path,
    mode: str,
    work: Callable[[StateStore], Coroutine[Any, Any, T]],
    format_result: Callable[[T], tuple[Json, str | None]],
) -> None:
    loop = asyncio.get_running_loop()
    with progress.reporting(None):
        task = loop.create_task(
            _run_background(
                space, settings, run_id, mode=mode, work=work, format_result=format_result
            )
        )
    space.track(run_id, state_path, task)


async def council_start(
    space: Workspace,
    question: str,
    *,
    cwd: str | None = None,
    size: int = 3,
    strategy: Strategy | None = None,
) -> Json:
    if not 2 <= size <= MAX_COUNCIL:
        raise OrchestraError(f"size must be between 2 and {MAX_COUNCIL}")
    text = queries.prepare_council(question)
    project = space.project(cwd)
    settings = _agents_allowed(space.settings(project, strategy), "council")
    with service.open_store(settings) as store:
        run_id = store.start_run("council")
        store.set_meta(run_id, "cwd", str(project.root))
        store.set_meta(run_id, "task", views.text(text)[:500])
        store.add_event(run_id, "council started")
        state_path = store.path
    _start_job(
        space,
        settings,
        run_id,
        state_path=state_path,
        mode="council",
        work=lambda bg_store: queries.run_council_for(
            settings, bg_store, run_id, text, project.root, size=size, strategy=strategy
        ),
        format_result=_format_council,
    )
    return {"run_id": run_id, "mode": "council", "status": monitoring.RUNNING, "done": False}


async def review_start(
    space: Workspace,
    *,
    cwd: str | None = None,
    base: str | None = None,
    strategy: Strategy | None = None,
) -> Json:
    project = space.project(cwd)
    settings = _agents_allowed(space.settings(project, strategy), "review")
    diff, target = await queries.prepare_review(project.root, base=base or None)
    with service.open_store(settings) as store:
        run_id = store.start_run("review")
        store.set_meta(run_id, "cwd", str(project.root))
        store.set_meta(run_id, "task", f"review {target}")
        store.add_event(run_id, f"review started ({target})")
        state_path = store.path
    _start_job(
        space,
        settings,
        run_id,
        state_path=state_path,
        mode="review",
        work=lambda bg_store: queries.run_review_for(
            settings,
            bg_store,
            run_id,
            diff=diff,
            target=target,
            cwd=project.root,
            strategy=strategy,
        ),
        format_result=_format_review,
    )
    return {
        "run_id": run_id,
        "mode": "review",
        "status": monitoring.RUNNING,
        "done": False,
        "target": target,
    }


def _visible(space: Workspace, run_id: int, meta: Mapping[str, str]) -> bool:
    """All projects share one database. A client reads the runs it started and those of the
    folder it was started in (or of one above or below it), whatever ``cwd`` it names."""
    where = meta.get("repo") or meta.get("cwd")
    if run_id in space.started or not where:  # `ask` and `council` of the CLI do not say
        return run_id in space.started
    ran = Path(where).resolve()
    return ran.is_relative_to(space.root) or space.root.is_relative_to(ran)


def _refuse_foreign(store: StateStore, run_id: int, space: Workspace) -> None:
    if not _visible(space, run_id, store.meta(run_id)):
        raise OrchestraError(f"no run with id {run_id} in {space.root}")


def _load_result(raw: str | None) -> Json | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


async def run_result(space: Workspace, run_id: int, *, cwd: str | None = None) -> Json:
    project = space.project(cwd)
    settings = space.settings(project, None)
    with service.open_store(settings) as store:
        try:
            _refuse_foreign(store, run_id, space)
            monitoring.reap_dead(store, run_id)
            shot = monitoring.snapshot(store, run_id)
        except KeyError:
            raise OrchestraError(f"no run with id {run_id}") from None
        meta = store.meta(run_id)
    error = views.text(meta[ERROR_META_KEY]) if ERROR_META_KEY in meta else None
    return {
        "run_id": shot.run_id,
        "mode": shot.mode,
        "status": shot.status,
        "done": shot.final,
        "cancel_requested": shot.cancel_requested,
        "created_at": shot.created_at.isoformat(),
        "finished_at": shot.finished_at.isoformat() if shot.finished_at else None,
        "steps": [
            {"index": s.index, "kind": s.kind, "status": s.status, "detail": views.text(s.detail)}
            for s in shot.steps
        ],
        "branch": shot.branch,
        "commit": shot.commit,
        "result": _load_result(meta.get(RESULT_META_KEY)),
        "error": error,
    }


async def history(
    space: Workspace, *, cwd: str | None = None, limit: int = 20, mode: str | None = None
) -> Json:
    if not 1 <= limit <= MAX_HISTORY:
        raise OrchestraError(f"limit must be between 1 and {MAX_HISTORY}")
    project = space.project(cwd)
    settings = space.settings(project, None)
    with service.open_store(settings) as store:

        def recent() -> list[tuple[RunSummary, RunCost]]:
            rows = monitoring.recent(store, limit=_HISTORY_DEPTH, mode=mode or None)
            return [row for row in rows if _visible(space, row[0].id, store.meta(row[0].id))][
                :limit
            ]

        rows = recent()
        open_runs = [x.id for x, _ in rows if x.status == monitoring.RUNNING]
        reaped = [monitoring.reap_dead(store, run_id) for run_id in open_runs]
        if any(reaped):
            rows = recent()
        return {
            "runs": [
                views.run_row(summary, cost, store.meta(summary.id).get("task"))
                for summary, cost in rows
            ]
        }


async def run_log(
    space: Workspace,
    run_id: int,
    *,
    cwd: str | None = None,
    after: int = 0,
    limit: int = 200,
) -> Json:
    if after < 0:
        raise OrchestraError("after must be 0 or greater")
    if not 1 <= limit <= monitoring.MAX_PAGE:
        raise OrchestraError(f"limit must be between 1 and {monitoring.MAX_PAGE}")
    project = space.project(cwd)
    settings = space.settings(project, None)
    with service.open_store(settings) as store:
        try:
            _refuse_foreign(store, run_id, space)
            monitoring.reap_dead(store, run_id)
            page = monitoring.events_since(store, run_id, after=after, limit=limit)
        except KeyError:
            raise OrchestraError(f"no run with id {run_id}") from None
    return {
        "run_id": run_id,
        "status": page.status,
        "complete": page.complete,
        "cursor": page.cursor,
        "more": page.more,
        "events": [
            {
                "id": event.id,
                "run_id": event.run_id,
                "at": event.at.isoformat(),
                "line": views.text(event.line),
            }
            for event in page.events
        ],
    }


async def run_diff(
    space: Workspace,
    run_id: int,
    *,
    cwd: str | None = None,
    limit: int = branches.DIFF_LIMIT,
) -> Json:
    if not 1 <= limit <= branches.DIFF_LIMIT:
        raise OrchestraError(f"limit must be between 1 and {branches.DIFF_LIMIT}")
    project = space.project(cwd)
    settings = space.settings(project, None)
    with service.open_store(settings) as store:
        try:
            _refuse_foreign(store, run_id, space)
            found = await branches.diff(store, run_id, limit=limit)
        except KeyError:
            raise OrchestraError(f"no run with id {run_id}") from None
    return {
        "run_id": found.branch.run_id,
        "branch": found.branch.branch,
        "base": found.branch.base,
        "status": found.branch.status,
        "commit": found.branch.commit,
        "merged": found.branch.merged,
        "proof": found.proof,
        "stat": views.text(found.stat),
        "diff": views.text(found.diff),
        "truncated": found.truncated,
    }


async def estimate(
    space: Workspace,
    *,
    mode: str = "auto",
    cwd: str | None = None,
    strategy: Strategy | None = None,
) -> Json:
    project = space.project(cwd)
    settings = space.settings(project, strategy)
    found = await app_runs.estimate_run(settings, mode, strategy=strategy)
    payload = dict(found.as_json())
    payload["notes"] = [views.text(note) for note in found.notes]
    return payload
