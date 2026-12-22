"""Run-like operations: one run, resume, estimate, race, escalate and batch.

Each operation builds its own providers and state store from ``settings`` and awaits
the engine, so a caller only chooses *what* to run and *how a person takes part*
(:class:`Hooks`). The CLI awaits it with ``asyncio.run``; a long-lived host (window,
MCP server) awaits it on its own event loop as a background operation.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from orchestra import autoroute, batch, escalate, estimate, events, race, service
from orchestra.application.interaction import Restricted
from orchestra.core import owner
from orchestra.core.config import Settings, Strategy, Tier
from orchestra.core.env import DEPTH_VAR, current_depth
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes.decisions import ApprovePlan, CallbackDecider, Confirm, Decider, RepairNote
from orchestra.modes.pipelines import get_mode
from orchestra.modes.run import Emit, RunEngine, RunReport
from orchestra.roles import RoleSpec
from orchestra.routing.load import ProviderLoad


def _silent(_line: str) -> None:
    return None


def _no_scope(_index: int) -> AbstractContextManager[None]:
    return nullcontext()


@dataclass(frozen=True, slots=True)
class Hooks:
    """How the caller watches a run and where a person takes part.

    A person takes part either through ``decider`` (a window, or a host policy such
    as :class:`~orchestra.application.interaction.NoOperator`) or through the older
    blocking callbacks (the terminal), not both. A ``None`` callback turns its point
    off, so a host with no person at hand must pass a ``decider``."""

    emit: Emit = _silent
    decider: Decider | None = None
    #: Asked before edits, checks and the commit (``run --confirm``).
    confirm: Confirm | None = None
    #: Asked about risky changes before the commit, also without ``confirm``. Leave it out
    #: where several runs could ask at once: such a run then stops and can be resumed.
    risky: Confirm | None = None
    #: The plan gate (``--approve-plan``).
    approve_plan: ApprovePlan | None = None
    #: A person's note before each repair round. Not used by a race: its racers
    #: repair at the same time and one person cannot answer all of them.
    repair_note: RepairNote | None = None
    #: Entered around each batch task (index from 1), e.g. to tag its output.
    task_scope: Callable[[int], AbstractContextManager[None]] = field(default=_no_scope)
    #: Typed events of the operation (``orchestra.events.Envelope``), as they happen.
    on_event: Callable[[events.Envelope], None] | None = None
    #: The operation's id in those events; a new one when ``None``.
    operation_id: str | None = None

    def publisher(self) -> events.Publish:
        if self.on_event is None:
            return events.no_events
        return events.Operation(self.on_event, self.operation_id).publish

    def deciding(self) -> Decider:
        if self.decider is None:
            return CallbackDecider(self.confirm, self.approve_plan, self.repair_note, self.risky)
        if self.confirm or self.approve_plan or self.repair_note or self.risky:
            raise OrchestraError("pass either a decider or the callbacks, not both")
        return self.decider


def refuse_nested(command: str) -> None:
    """Refuse an operation that starts agents when an agent ai-orchestra launched
    called it: a plugin must not recurse or spend the quota twice. Every operation
    here checks it itself, so no caller can skip it."""
    depth = current_depth()
    if depth > 0:
        raise OrchestraError(
            f"'{command}' was called from inside an agent that ai-orchestra itself "
            f"launched ({DEPTH_VAR}={depth}); nested runs are refused so a plugin cannot "
            "recurse or spend quota twice. Run it from your own terminal or host session."
        )


def refuse_inside_run(store: StateStore, command: str) -> None:
    """The same refusal when ``ORCHESTRA_DEPTH`` did not arrive: a client may start its
    MCP servers with a filtered environment. One of this process's ancestors owning a
    run that is still running means an agent ai-orchestra launched called us."""
    for pid, token in owner.ancestors():
        if running := store.running_owned_by(pid, token):
            raise OrchestraError(
                f"'{command}' was called from inside an agent that ai-orchestra run "
                f"#{running[0]} launched (process {pid}); nested runs are refused so a "
                "plugin cannot recurse or spend quota twice."
            )


def check_plan_step(settings: Settings, mode_name: str) -> None:
    """The plan gate needs a mode that plans."""
    if "plan" not in get_mode(settings, mode_name).steps:
        raise OrchestraError(
            f"--approve-plan needs a mode with a plan step; mode {mode_name!r} has none "
            "(try --mode auto or --mode refactor)"
        )


def _task_text(task: str) -> str:
    text = task.strip()
    if not text:
        raise OrchestraError("empty task")
    return text


def _engine(
    settings: Settings,
    store: StateStore,
    hooks: Hooks,
    decider: Decider,
    strategy: Strategy | None,
    *,
    load: ProviderLoad | None = None,
) -> RunEngine:
    return RunEngine(
        settings,
        service.build_providers(settings),
        store,
        emit=hooks.emit,
        strategy=strategy,
        load=load,
        decider=decider,
        on_event=hooks.publisher(),
    )


async def run(
    settings: Settings,
    mode: str,
    task: str,
    cwd: Path,
    *,
    hooks: Hooks = Hooks(),
    strategy: Strategy | None = None,
    dry_run: bool = False,
) -> RunReport:
    """One task in one worktree: ``orchestra run``."""
    decider = hooks.deciding()
    if decider.gates_plan:
        check_plan_step(settings, mode)
    text = _task_text(task)
    if not dry_run:
        refuse_nested("run")
    with service.open_store(settings) as store:
        engine = _engine(settings, store, hooks, decider, strategy)
        return await engine.run(mode, text, cwd, dry_run=dry_run)


async def resume(
    settings: Settings,
    run_id: int,
    *,
    hooks: Hooks = Hooks(),
    strategy: Strategy | None = None,
) -> RunReport:
    """Continue a stopped run from its last finished step: ``orchestra run --resume``."""
    decider = hooks.deciding()
    refuse_nested("run")
    with service.open_store(settings) as store:
        engine = _engine(settings, store, hooks, decider, strategy)
        return await engine.resume(run_id)


async def estimate_run(
    settings: Settings, mode_name: str, *, strategy: Strategy | None = None
) -> estimate.Estimate:
    """What ``run`` would call and roughly cost, without calling any agent."""
    mode = get_mode(settings, mode_name)
    providers = service.build_providers(settings)
    with service.open_store(settings) as store:
        router = await autoroute.make_router(settings, providers, store, strategy)
        engine = RunEngine(settings, providers, store, strategy=strategy)
        roles = engine.pick_roles(router, mode)
        calls = estimate.mode_calls(mode, roles, settings.verify)
        notes = estimate.handoff_note(roles, settings.verify) if calls else []
        return estimate.build(f"run --mode {mode_name}", calls, store, router.pools, notes=notes)


async def run_race(
    settings: Settings,
    mode: str,
    task: str,
    cwd: Path,
    racers: Sequence[RoleSpec],
    *,
    hooks: Hooks = Hooks(),
    strategy: Strategy | None = None,
    dry_run: bool = False,
) -> race.RaceReport:
    """The same task for agents of different vendors at once; the best result wins."""
    race.check_racers(racers)
    # racers repair at the same time: one person cannot write a note for each
    decider = Restricted(hooks.deciding(), notes=False)
    if decider.gates_plan:
        check_plan_step(settings, mode)
    text = _task_text(task)
    if not dry_run:
        refuse_nested("run")
    with service.open_store(settings) as store:
        engine = _engine(settings, store, hooks, decider, strategy, load=ProviderLoad())
        return await race.run_race(
            engine, mode, text, cwd, racers, dry_run=dry_run, emit=hooks.emit
        )


async def run_escalation(
    settings: Settings,
    mode: str,
    task: str,
    cwd: Path,
    *,
    start: Tier = "quick",
    hooks: Hooks = Hooks(),
    strategy: Strategy | None = None,
    dry_run: bool = False,
) -> escalate.EscalationReport:
    """Start with a cheap agent and move up a tier only when the checks fail."""
    decider = hooks.deciding()
    if decider.gates_plan:
        check_plan_step(settings, mode)
    text = _task_text(task)
    if not dry_run:
        refuse_nested("run")
    with service.open_store(settings) as store:
        engine = _engine(settings, store, hooks, decider, strategy)
        return await escalate.run_escalation(
            engine, mode, text, cwd, start=start, dry_run=dry_run, emit=hooks.emit
        )


async def run_batch(
    settings: Settings,
    tasks: Sequence[batch.BatchTask],
    mode: str,
    cwd: Path,
    *,
    parallel: int = 1,
    hooks: Hooks = Hooks(),
    strategy: Strategy | None = None,
    dry_run: bool = False,
    command: str = "run",
) -> batch.BatchReport:
    """Several tasks, each a separate run, at most ``parallel`` at a time. A batch has
    no plan gate and no repair notes: nobody can answer many runs at once. A decider's
    confirmations still apply, so a host policy cannot be skipped by batching."""
    decider = Restricted(hooks.deciding(), plan_gate=False, notes=False)
    for item in tasks:  # unknown modes fail before anything starts
        get_mode(settings, item.mode or mode)
    if not dry_run:
        refuse_nested(command)
    with service.open_store(settings) as store:
        engine = _engine(settings, store, hooks, decider, strategy, load=ProviderLoad())

        async def run_one(index: int, item: batch.BatchTask) -> RunReport:
            with hooks.task_scope(index), events.in_task(index):
                return await engine.run(item.mode or mode, item.task, cwd, dry_run=dry_run)

        return await batch.run_batch(tasks, run_one, parallel=parallel, emit=hooks.emit)
