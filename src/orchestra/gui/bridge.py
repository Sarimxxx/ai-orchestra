"""What the page may call: pywebview exposes every public method of :class:`Bridge`.

Only methods are public; all state is in ``_``-prefixed attributes, which pywebview
does not expose. Each method returns ``{"ok": true, …}`` or ``{"ok": false, "error":
…}`` and never raises, so the page always has something to show. pywebview runs each
call on its own thread: reads open their own state store (a SQLite connection belongs
to its thread), and anything slow runs on the host's loop.

The page is ours, but text in it came partly from agents; :mod:`orchestra.gui.page`
forbids every script but our own, so a crafted answer cannot call these methods.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, ParamSpec

from orchestra import __version__, batch, escalate, events, history, race, service
from orchestra.application import branches, mergequeue, monitoring, queries, races, status
from orchestra.application import runs as app_runs
from orchestra.application.projects import Project
from orchestra.core import progress
from orchestra.core.config import Settings, Tier
from orchestra.core.errors import OrchestraError
from orchestra.gui import views
from orchestra.gui.host import Context, Host, Json, question_context
from orchestra.modes.pipelines import all_modes, get_mode
from orchestra.roles import RoleSpec, parse_role

log = logging.getLogger(__name__)

_P = ParamSpec("_P")

#: The window's buttons and what each runs.
KINDS: dict[str, str] = {
    "ask": "ask",
    "council": "council",
    "review": "review",
    "fix": "run:fix",
    "feature": "run:auto",
    "race": "race",
    "escalate": "escalate",
    "batch": "batch",
}
#: Escalation starting tiers offered in the window.
ESCALATION_TIERS: tuple[Tier, ...] = escalate.TIERS[:-1]
#: Slow reads (quota reports of every CLI) give up after this many seconds.
READ_TIMEOUT_S = 120.0
#: The most runs one click merges.
MERGE_LIMIT = 50
_ESCALATE_RUNG_RE = re.compile(r"^escalate:\s+(quick|standard|deep)\s+→\s+(.+?)(?:\s+…)?$")


def _safe(method: Callable[_P, Json]) -> Callable[_P, Json]:
    @functools.wraps(method)
    def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> Json:
        try:
            return {"ok": True, **method(*args, **kwargs)}
        except OrchestraError as exc:
            return {"ok": False, "error": views.text(str(exc))}
        except KeyError as exc:
            return {"ok": False, "error": views.text(f"not found: {exc}")}
        except Exception as exc:  # the window shows it; the log has the traceback
            log.exception("bridge call %s failed", method.__name__)
            return {"ok": False, "error": views.text(f"{type(exc).__name__}: {exc}")}

    return wrapper


def _require_int(value: Any, name: str, *, minimum: int = 0, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise OrchestraError(f"{name} must be an integer")
    if value < minimum:
        raise OrchestraError(f"{name} must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise OrchestraError(f"{name} must be at most {maximum}")
    return value


def _require_str(
    value: Any, name: str, *, allow_empty: bool = True, max_len: int | None = None
) -> str:
    if not isinstance(value, str):
        raise OrchestraError(f"{name} must be a string")
    if not allow_empty and not value.strip():
        raise OrchestraError(f"{name} must not be empty")
    if max_len is not None and len(value) > max_len:
        raise OrchestraError(f"{name} is too long")
    return value


def _require_bool(value: Any, name: str, *, default: bool = False) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise OrchestraError(f"{name} must be a boolean")
    return value


def _require_dict(value: Any, name: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise OrchestraError(f"{name} must be an object")
    return value


def _require_racers(raw: Any) -> list[RoleSpec]:
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",") if part.strip()]
    elif isinstance(raw, (list, tuple)):
        items = []
        for entry in raw:
            if not isinstance(entry, str) or not entry.strip():
                raise OrchestraError("racers must be a list of non-empty strings")
            items.append(entry.strip())
    else:
        raise OrchestraError("racers must be a list of agent names")
    specs = [parse_role(item) for item in items]
    race.check_racers(specs)
    return specs


def _require_tier(raw: Any) -> Tier:
    tier = _require_str(raw, "start", allow_empty=False)
    if tier == "quick":
        return "quick"
    if tier == "standard":
        return "standard"
    raise OrchestraError(f"start tier must be quick or standard, not {tier!r}")


def _resumable_map(settings: Settings, run_ids: list[int]) -> dict[int, bool]:
    if not run_ids:
        return {}
    found: dict[int, bool] = {}
    with service.open_store(settings) as store:
        for rid in run_ids:
            try:
                found[rid] = app_runs.can_resume(store, rid)
            except KeyError:
                found[rid] = False
    return found


class Bridge:
    """The window's API (``pywebview.api.<method>`` in the page)."""

    def __init__(
        self,
        host: Host,
        *,
        project: Path | None = None,
        profile: str | None = None,
        lang: str = "en",
        on_ready: Callable[[], None] | None = None,
    ) -> None:
        self._host = host
        self._on_ready = on_ready
        self._profile = profile
        self._lang = lang
        self._project: Project | None = None
        self._pick_folder: Callable[[], str | None] | None = None
        if project is not None:
            self._open(project)

    # ----------------------------------------------------------------- helpers
    def _set_folder_picker(self, pick: Callable[[], str | None]) -> None:
        self._pick_folder = pick

    def _open(self, folder: Path) -> Project:
        path = folder.expanduser()
        if not path.is_dir():
            raise OrchestraError(f"not a folder: {path}")
        project = Project.at(path, profile=self._profile)
        project.settings()  # a broken .orchestra.toml shows up now, not mid-run
        self._project = project
        return project

    def _settings(self) -> Settings:
        project = self._project or Project.at(None, profile=self._profile)
        return project.settings()

    def _need_project(self) -> Project:
        if self._project is None:
            raise OrchestraError("choose a project folder first")
        return self._project

    def _project_view(self) -> Json | None:
        if self._project is None:
            return None
        root = self._project.root
        return {"path": str(root), "name": root.name, "git": (root / ".git").exists()}

    # ------------------------------------------------------------- the API
    @_safe
    def init(self) -> Json:
        """Called once by the page when the bridge is ready."""
        settings = self._settings()
        modes = [
            {"name": name, "writes": spec.writes, "has_plan": "plan" in spec.steps}
            for name, spec in sorted(all_modes(settings).items())
        ]
        return {
            "version": __version__,
            "lang": self._lang,
            "project": self._project_view(),
            "kinds": list(KINDS),
            "modes": modes,
            "tiers": list(ESCALATION_TIERS),
            "max_parallel": batch.MAX_PARALLEL,
        }

    @_safe
    def choose_folder(self) -> Json:
        if self._pick_folder is None:
            raise OrchestraError("no folder dialog in this window")
        chosen = self._pick_folder()
        if chosen:
            self._open(Path(chosen))
        return {"project": self._project_view()}

    @_safe
    def open_folder(self, path: str) -> Json:
        folder = _require_str(path, "path", allow_empty=False)
        self._open(Path(folder))
        return {"project": self._project_view()}

    @_safe
    def pools(self) -> Json:
        settings = self._settings()
        found = self._host.call(status.pools(settings), READ_TIMEOUT_S)
        return {
            "pools": [views.pool(row) for row in found],
            "agents": views.race_agents(found, settings),
        }

    @_safe
    def history(self, limit: int = 30) -> Json:
        size = _require_int(limit, "limit", minimum=1, maximum=200)
        with service.open_store(self._settings()) as store:
            rows = monitoring.recent(store, limit=size)
            return {
                "runs": [
                    views.run_row(
                        summary,
                        cost,
                        store.meta(summary.id).get("task"),
                        resumable=app_runs.can_resume(store, summary.id),
                    )
                    for summary, cost in rows
                ]
            }

    @_safe
    def estimate(self, kind: str, text: str = "", options: dict[str, Any] | None = None) -> Json:
        """Estimate agents and quota share before starting, without calling any agent."""
        action = _require_str(kind, "kind", allow_empty=False)
        body = _require_str(text, "text")
        opts = _require_dict(options, "options")
        settings = self._settings()

        async def compute() -> Json:
            if action in ("fix", "feature", "run"):
                default_mode = "fix" if action == "fix" else "auto"
                mode = _require_str(opts.get("mode", default_mode), "mode", allow_empty=False)
                get_mode(settings, mode)
                return views.estimate_view(await app_runs.estimate_run(settings, mode))
            if action == "race":
                mode = _require_str(opts.get("mode", "auto"), "mode", allow_empty=False)
                racers = _require_racers(opts.get("racers"))
                return views.estimate_view(await app_runs.estimate_race(settings, mode, racers))
            if action == "escalate":
                mode = _require_str(opts.get("mode", "auto"), "mode", allow_empty=False)
                start = _require_tier(opts.get("start", "quick"))
                return views.estimate_view(
                    await app_runs.estimate_escalation(settings, mode, start=start)
                )
            if action == "batch":
                mode = _require_str(opts.get("mode", "fix"), "mode", allow_empty=False)
                parallel = _require_int(
                    opts.get("parallel", 1), "parallel", minimum=1, maximum=batch.MAX_PARALLEL
                )
                tasks = app_runs.parse_batch_text(body, modes=sorted(all_modes(settings)))
                if not tasks:
                    raise OrchestraError("write at least one task first")
                return views.estimate_view(
                    await app_runs.estimate_batch(settings, tasks, mode, parallel=parallel)
                )
            raise OrchestraError(f"unknown estimate kind {action!r}")

        return {"estimate": self._host.call(compute(), READ_TIMEOUT_S)}

    @_safe
    def start(self, kind: str, text: str = "", options: dict[str, Any] | None = None) -> Json:
        """Start a button's work in the background; returns its operation id at once."""
        action = _require_str(kind, "kind", allow_empty=False)
        body = _require_str(text, "text")
        opts = _require_dict(options, "options")
        if action not in KINDS:
            raise OrchestraError(f"unknown action {action!r}")
        project = self._need_project()
        settings = project.settings()
        work = self._work(action, body, project.root, settings, opts)
        title = body.strip().splitlines()[0][:120] if body.strip() else action
        return {"op": self._host.submit(action, title, work)}

    @_safe
    def resume(self, run_id: int, options: dict[str, Any] | None = None) -> Json:
        """Resume a stopped run from its last finished step."""
        rid = _require_int(run_id, "run_id", minimum=1)
        opts = _require_dict(options, "options")
        with service.open_store(self._settings()) as store:
            if not app_runs.can_resume(store, rid):
                raise OrchestraError(f"run {rid} cannot be resumed")
            meta = store.meta(rid)
        # the settings of the run's own project, whichever is open in the window
        settings = Project.at(Path(meta["cwd"]), profile=self._profile).settings()
        mode_name = meta.get("mode", "")
        task_text = meta.get("task", "")
        plan_gate = _require_bool(opts.get("plan"), "plan", default=False) and (
            mode_name != "" and "plan" in get_mode(settings, mode_name).steps
        )
        confirms = _require_bool(opts.get("confirm"), "confirm", default=True)
        title = history.one_line(task_text, 120) if task_text.strip() else f"resume #{rid}"

        async def work(ctx: Context) -> Json:
            decider = self._host.decider.scoped(
                confirms=confirms, plan_gate=plan_gate, op_id=ctx.operation_id
            )
            hooks = app_runs.Hooks(
                decider=decider, on_event=ctx.on_event, operation_id=ctx.operation_id
            )
            try:
                report = await app_runs.resume(settings, rid, hooks=hooks)
            except asyncio.CancelledError:
                with service.open_store(settings) as own:
                    if own.run_status(rid) == "running":
                        own.mark_cancelled(rid)
                raise
            resumable = _resumable_map(settings, [report.run_id] if report.run_id else [])
            return views.run_report(
                report,
                resumable=resumable.get(report.run_id or -1, False),
            )

        return {"op": self._host.submit("resume", title, work, resumes=rid)}

    def _work(
        self, kind: str, text: str, root: Path, settings: Settings, opts: dict[str, Any]
    ) -> Callable[[Context], Any]:
        if kind in ("ask", "council", "review"):
            if kind != "review" and not text.strip():
                raise OrchestraError("write a question first")

            async def query(ctx: Context) -> Json:
                with progress.reporting(ctx.activity):
                    if kind == "ask":
                        return views.answer(await queries.ask(settings, text, root))
                    if kind == "council":
                        return views.council(await queries.council(settings, text, root))
                    return views.review(await queries.review(settings, root))

            return query

        confirms = _require_bool(opts.get("confirm"), "confirm", default=True)
        if kind == "race":
            return self._race_work(text, root, settings, opts, confirms)
        if kind == "escalate":
            return self._escalate_work(text, root, settings, opts, confirms)
        if kind == "batch":
            return self._batch_work(text, root, settings, opts, confirms)

        mode = KINDS[kind].removeprefix("run:")
        if not text.strip():
            raise OrchestraError("describe the task first")
        plan_gate = _require_bool(opts.get("plan"), "plan", default=True) and (
            "plan" in get_mode(settings, mode).steps
        )

        async def run(ctx: Context) -> Json:
            decider = self._host.decider.scoped(
                confirms=confirms, plan_gate=plan_gate, op_id=ctx.operation_id
            )
            hooks = app_runs.Hooks(
                decider=decider, on_event=ctx.on_event, operation_id=ctx.operation_id
            )
            report = await app_runs.run(settings, mode, text, root, hooks=hooks)
            resumable = _resumable_map(settings, [report.run_id] if report.run_id else [])
            return views.run_report(report, resumable=resumable.get(report.run_id or -1, False))

        return run

    def _race_work(
        self, text: str, root: Path, settings: Settings, opts: dict[str, Any], confirms: bool
    ) -> Callable[[Context], Any]:
        if not text.strip():
            raise OrchestraError("describe the task first")
        mode = _require_str(opts.get("mode", "auto"), "mode", allow_empty=False)
        get_mode(settings, mode)
        racers = _require_racers(opts.get("racers"))
        plan_gate = _require_bool(opts.get("plan"), "plan", default=True) and (
            "plan" in get_mode(settings, mode).steps
        )

        async def run_race_op(ctx: Context) -> Json:
            decider = self._host.decider.scoped(
                confirms=confirms, plan_gate=plan_gate, op_id=ctx.operation_id
            )

            def on_event(env: events.Envelope) -> None:
                ctx.on_event(env)
                if isinstance(env.payload, events.RunStarted) and env.payload.parent:
                    label = race.current_racer()
                    if label:
                        self._host.emit_label(ctx.operation_id, env.payload.run_id, label)

            hooks = app_runs.Hooks(
                decider=decider,
                on_event=on_event,
                operation_id=ctx.operation_id,
                emit=lambda line: self._host.emit_line(ctx.operation_id, line),
            )
            report = await app_runs.run_race(settings, mode, text, root, racers, hooks=hooks)
            if report.race_id is None:
                return {
                    "ok": False,
                    "type": "race",
                    "status": report.status,
                    "race_id": None,
                    "mode": f"race:{report.mode}",
                    "task": views.text(report.task),
                    "winner": None,
                    "winner_branch": None,
                    "decided_by": report.decided_by,
                    "reason": views.text(report.reason) if report.reason else None,
                    "judge": report.judge,
                    "previous_winner": None,
                    "previous_decided_by": None,
                    "merged_run_id": None,
                    "excluded": [],
                    "notes": [views.text(n) for n in report.notes],
                    "racers": [],
                }
            with service.open_store(settings) as store:
                view = await races.compare(store, report.race_id)
            return views.race_view(view)

        return run_race_op

    def _escalate_work(
        self, text: str, root: Path, settings: Settings, opts: dict[str, Any], confirms: bool
    ) -> Callable[[Context], Any]:
        if not text.strip():
            raise OrchestraError("describe the task first")
        mode = _require_str(opts.get("mode", "auto"), "mode", allow_empty=False)
        get_mode(settings, mode)
        start = _require_tier(opts.get("start", "quick"))
        plan_gate = _require_bool(opts.get("plan"), "plan", default=True) and (
            "plan" in get_mode(settings, mode).steps
        )

        async def run_esc_op(ctx: Context) -> Json:
            decider = self._host.decider.scoped(
                confirms=confirms, plan_gate=plan_gate, op_id=ctx.operation_id
            )
            current_label: str = start

            def emit_line(line: str) -> None:
                nonlocal current_label
                match = _ESCALATE_RUNG_RE.match(line.strip())
                if match:
                    current_label = f"{match.group(1)} · {match.group(2)}"
                self._host.emit_line(ctx.operation_id, line)

            def on_event(env: events.Envelope) -> None:
                ctx.on_event(env)
                if isinstance(env.payload, events.RunStarted) and env.payload.parent:
                    self._host.emit_label(ctx.operation_id, env.payload.run_id, current_label)

            hooks = app_runs.Hooks(
                decider=decider,
                on_event=on_event,
                operation_id=ctx.operation_id,
                emit=emit_line,
            )
            report = await app_runs.run_escalation(
                settings, mode, text, root, start=start, hooks=hooks
            )
            ids = [
                r.report.run_id
                for r in report.rungs
                if r.report is not None and r.report.run_id is not None
            ]
            return views.escalation_report(report, _resumable_map(settings, ids))

        return run_esc_op

    def _batch_work(
        self, text: str, root: Path, settings: Settings, opts: dict[str, Any], confirms: bool
    ) -> Callable[[Context], Any]:
        mode = _require_str(opts.get("mode", "fix"), "mode", allow_empty=False)
        parallel = _require_int(
            opts.get("parallel", 1), "parallel", minimum=1, maximum=batch.MAX_PARALLEL
        )
        tasks = app_runs.parse_batch_text(text, modes=sorted(all_modes(settings)))
        if not tasks:
            raise OrchestraError("write at least one task first")
        for item in tasks:
            get_mode(settings, item.mode or mode)

        async def run_batch_op(ctx: Context) -> Json:
            decider = self._host.decider.scoped(
                confirms=confirms, plan_gate=False, op_id=ctx.operation_id
            )

            def task_scope(index: int) -> Any:
                title = history.one_line(tasks[index - 1].task, 80)
                return question_context(task=index, task_title=title)

            def on_event(env: events.Envelope) -> None:
                ctx.on_event(env)
                if isinstance(env.payload, events.RunStarted) and env.task_index is not None:
                    idx = env.task_index
                    if 1 <= idx <= len(tasks):
                        label = f"#{idx} · {history.one_line(tasks[idx - 1].task, 48)}"
                        self._host.emit_label(ctx.operation_id, env.payload.run_id, label)

            hooks = app_runs.Hooks(
                decider=decider,
                on_event=on_event,
                operation_id=ctx.operation_id,
                emit=lambda line: self._host.emit_line(ctx.operation_id, line),
                task_scope=task_scope,
                stopped=ctx.stopping,
            )
            report = await app_runs.run_batch(
                settings, tasks, mode, root, parallel=parallel, hooks=hooks
            )
            ids = [
                o.report.run_id
                for o in report.outcomes
                if o.report is not None and o.report.run_id is not None
            ]
            return views.batch_report(report, _resumable_map(settings, ids))

        return run_batch_op

    @_safe
    def poll(self, after: int = 0) -> Json:
        cursor = _require_int(after, "after", minimum=0)
        if self._on_ready is not None:  # the page got init's answer and runs: it works
            ready, self._on_ready = self._on_ready, None
            ready()
        return self._host.poll(cursor)

    @_safe
    def result(self, op_id: str) -> Json:
        oid = _require_str(op_id, "op_id", allow_empty=False)
        return self._host.result(oid)

    @_safe
    def answer(self, question_id: str, answer: str, note: str = "") -> Json:
        qid = _require_str(question_id, "question_id", allow_empty=False)
        choice = _require_str(answer, "answer", allow_empty=False)
        note_text = _require_str(note, "note")
        if not self._host.decider.answer(qid, choice, note_text):
            raise OrchestraError("this question is closed already")
        return {}

    @_safe
    def cancel(self, op_id: str) -> Json:
        oid = _require_str(op_id, "op_id", allow_empty=False)
        return {"stopping": self._host.cancel(oid)}

    @_safe
    def run_detail(self, run_id: int) -> Json:
        rid = _require_int(run_id, "run_id", minimum=1)
        with service.open_store(self._settings()) as store:
            snap = monitoring.snapshot(store, rid)
            meta = store.meta(snap.run_id)
            return {
                "run": {
                    "id": snap.run_id,
                    "mode": snap.mode,
                    "status": snap.status,
                    "task": views.text(meta.get("task")),
                    "branch": snap.branch,
                    "commit": snap.commit,
                    "merged": meta.get("merged"),
                    "proof": meta.get("proof") or None,
                    "parent": snap.parent,
                    "children": list(snap.children),
                    "resumable": app_runs.can_resume(store, snap.run_id),
                    "is_race": snap.mode.startswith("race:"),
                    "steps": [
                        {
                            "index": step.index,
                            "kind": step.kind,
                            "status": step.status,
                            "detail": views.text(step.detail),
                        }
                        for step in snap.steps
                    ],
                }
            }

    @_safe
    def run_log(self, run_id: int, after: int = 0) -> Json:
        rid = _require_int(run_id, "run_id", minimum=1)
        cursor = _require_int(after, "after", minimum=0)
        with service.open_store(self._settings()) as store:
            page = monitoring.events_since(store, rid, after=cursor, limit=500)
        return {
            "lines": [
                {"run": event.run_id, "at": event.at.isoformat(), "text": views.text(event.line)}
                for event in page.events
            ],
            "cursor": page.cursor,
            "complete": page.complete,
        }

    @_safe
    def race_detail(self, race_id: int) -> Json:
        rid = _require_int(race_id, "race_id", minimum=1)
        settings = self._settings()

        async def read() -> races.RaceView:
            with service.open_store(settings) as store:
                return await races.compare(store, rid)

        return {"race": views.race_view(self._host.call(read(), READ_TIMEOUT_S))}

    @_safe
    def race_choose(self, race_id: int, run_id: int, reason: str = "") -> Json:
        rid = _require_int(race_id, "race_id", minimum=1)
        winner_id = _require_int(run_id, "run_id", minimum=1)
        note = _require_str(reason, "reason", max_len=500)
        settings = self._settings()

        async def pick() -> races.RaceView:
            with service.open_store(settings) as store:
                return await races.choose(store, rid, winner_id, reason=note)

        return {"race": views.race_view(self._host.call(pick(), READ_TIMEOUT_S, finish=True))}

    @_safe
    def diff(self, run_id: int) -> Json:
        rid = _require_int(run_id, "run_id", minimum=1)
        settings = self._settings()

        async def read() -> branches.RunDiff:
            with service.open_store(settings) as store:
                return await branches.diff(store, rid)

        found: branches.RunDiff = self._host.call(read(), READ_TIMEOUT_S)
        return {
            "branch": found.branch.branch,
            "stat": views.text(found.stat),
            "diff": views.text(found.diff),
            "truncated": found.truncated,
            "full": f"git diff {found.branch.base} {found.branch.branch}",
        }

    @_safe
    def merge(self, run_ids: list[int]) -> Json:
        """Merge finished runs one after another (``orchestra merge``) in the background. The
        merged code is checked first; then a card asks before the project's branch moves."""
        if not isinstance(run_ids, list) or not 1 <= len(run_ids) <= MERGE_LIMIT:
            raise OrchestraError(f"choose 1 to {MERGE_LIMIT} runs to merge")
        ids = [_require_int(run_id, "run_id", minimum=1) for run_id in run_ids]
        settings = self._settings()

        async def work(ctx: Context) -> Json:
            def emit(line: str) -> None:
                self._host.emit_line(ctx.operation_id, line)

            with service.open_store(settings) as store:
                queue = await mergequeue.prepare(settings, store, ids, emit=emit)
                view = {"op": ctx.operation_id, **views.merge_queue(queue)}
                try:
                    agreed = await self._agreed(queue, view)
                except asyncio.CancelledError:
                    mergequeue.leave(store, queue, declined=True)
                    raise
                if not agreed:
                    mergequeue.leave(store, queue, declined=bool(queue.merged))
                    return views.merge_report(queue, None)

            async def land() -> str:  # on its own: a stopped operation must not close its store
                with service.open_store(settings) as own:
                    return await mergequeue.land(own, queue, accept_unproven=bool(queue.doubts))

            landing = asyncio.create_task(land())
            self._host.finish_first(landing)
            return views.merge_report(queue, await asyncio.shield(landing))

        title = "#" + ", #".join(map(str, ids))
        return {"op": self._host.submit("merge", title, work)}

    async def _agreed(self, queue: mergequeue.Queue, view: Json) -> bool:
        """One question about the merge, and a second one if the result is not proven."""
        if not queue.merged:
            return False
        ask = self._host.decider.confirm_merge
        if not await ask({**view, "unproven": False}):
            return False
        return not queue.doubts or await ask({**view, "unproven": True})
