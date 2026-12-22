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

import functools
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any, ParamSpec

from orchestra import __version__, service
from orchestra.application import branches, monitoring, queries, status
from orchestra.application import runs as app_runs
from orchestra.application.projects import Project
from orchestra.core import progress
from orchestra.core.config import Settings
from orchestra.core.errors import OrchestraError
from orchestra.gui import views
from orchestra.gui.host import Context, Host, Json
from orchestra.modes.pipelines import get_mode

log = logging.getLogger(__name__)

_P = ParamSpec("_P")

#: The window's buttons and what each runs.
KINDS: dict[str, str] = {
    "ask": "ask",
    "council": "council",
    "review": "review",
    "fix": "run:fix",
    "feature": "run:auto",
}
#: Slow reads (quota reports of every CLI) give up after this many seconds.
READ_TIMEOUT_S = 120.0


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
        return {
            "version": __version__,
            "lang": self._lang,
            "project": self._project_view(),
            "kinds": list(KINDS),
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
        self._open(Path(path))
        return {"project": self._project_view()}

    @_safe
    def pools(self) -> Json:
        found = self._host.call(status.pools(self._settings()), READ_TIMEOUT_S)
        return {"pools": [views.pool(row) for row in found]}

    @_safe
    def history(self, limit: int = 30) -> Json:
        with service.open_store(self._settings()) as store:
            rows = monitoring.recent(store, limit=max(1, min(int(limit), 200)))
            return {
                "runs": [
                    views.run_row(summary, cost, store.meta(summary.id).get("task"))
                    for summary, cost in rows
                ]
            }

    @_safe
    def start(self, kind: str, text: str = "", options: dict[str, Any] | None = None) -> Json:
        """Start a button's work in the background; returns its operation id at once."""
        if kind not in KINDS:
            raise OrchestraError(f"unknown action {kind!r}")
        project = self._need_project()
        settings = project.settings()
        opts = options or {}
        work = self._work(kind, text, project.root, settings, opts)
        title = text.strip().splitlines()[0][:120] if text.strip() else kind
        return {"op": self._host.submit(kind, title, work)}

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
        mode = KINDS[kind].removeprefix("run:")
        if not text.strip():
            raise OrchestraError("describe the task first")
        plan_gate = bool(opts.get("plan", True)) and "plan" in get_mode(settings, mode).steps
        decider = self._host.decider.scoped(
            confirms=bool(opts.get("confirm", True)), plan_gate=plan_gate
        )

        async def run(ctx: Context) -> Json:
            hooks = app_runs.Hooks(
                decider=decider, on_event=ctx.on_event, operation_id=ctx.operation_id
            )
            return views.run_report(await app_runs.run(settings, mode, text, root, hooks=hooks))

        return run

    @_safe
    def poll(self, after: int = 0) -> Json:
        if self._on_ready is not None:  # the page got init's answer and runs: it works
            ready, self._on_ready = self._on_ready, None
            ready()
        return self._host.poll(int(after))

    @_safe
    def answer(self, question_id: str, answer: str, note: str = "") -> Json:
        if not self._host.decider.answer(str(question_id), str(answer), str(note)):
            raise OrchestraError("this question is closed already")
        return {}

    @_safe
    def cancel(self, op_id: str) -> Json:
        return {"stopping": self._host.cancel(str(op_id))}

    @_safe
    def run_detail(self, run_id: int) -> Json:
        with service.open_store(self._settings()) as store:
            snap = monitoring.snapshot(store, int(run_id))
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
        with service.open_store(self._settings()) as store:
            page = monitoring.events_since(store, int(run_id), after=int(after), limit=500)
        return {
            "lines": [
                {"run": event.run_id, "at": event.at.isoformat(), "text": views.text(event.line)}
                for event in page.events
            ],
            "cursor": page.cursor,
            "complete": page.complete,
        }

    @_safe
    def diff(self, run_id: int) -> Json:
        settings = self._settings()

        async def read() -> branches.RunDiff:
            with service.open_store(settings) as store:
                return await branches.diff(store, int(run_id))

        found: branches.RunDiff = self._host.call(read(), READ_TIMEOUT_S)
        return {
            "branch": found.branch.branch,
            "stat": views.text(found.stat),
            "diff": views.text(found.diff),
            "truncated": found.truncated,
            "full": f"git diff {found.branch.base} {found.branch.branch}",
        }

    @_safe
    def merge_check(self, run_id: int) -> Json:
        settings = self._settings()

        async def check() -> branches.MergeTarget:
            with service.open_store(settings) as store:
                return await branches.merge_target(store, int(run_id))

        target: branches.MergeTarget = self._host.call(check(), READ_TIMEOUT_S)
        return {
            "branch": target.branch.branch,
            "into": target.into,
            "repo": str(target.branch.repo),
            "clean": target.clean,
            "unproven": target.unproven,
            "proof": target.proof,
            "head": target.head,
        }

    @_safe
    def merge(self, run_id: int, into: str, head: str, accept_unproven: bool = False) -> Json:
        """Only after the person agreed in the window to merge commit ``head`` into
        ``into``, and in a second question to a result that nothing checked."""
        settings = self._settings()

        async def go() -> str:
            with service.open_store(settings) as store:
                return await branches.merge(
                    store,
                    int(run_id),
                    into=str(into),
                    head=str(head),
                    accept_unproven=accept_unproven is True,
                )

        return {"commit": self._host.call(go(), READ_TIMEOUT_S, finish=True)}
