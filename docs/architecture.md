# Architecture

ai-orchestra is a local command-line controller. It never talks to a model API: it starts
the vendors' own CLIs (`claude`, `codex`, `agy`, `copilot`, `opencode`) as child
processes, each running its own agent loop on the user's own login (ADR 0001, 0011). The
controller decides **who** works, **where** and **when it is done**; the agents decide how.

```mermaid
flowchart TB
    CLI[cli.py<br/>argparse, terminal I/O, exit codes] --> SVC[service.py / autoroute.py<br/>ask, council, review]
    CLI --> ENG[modes/run.py RunEngine<br/>verify-first runs]
    CLI --> CTL[runctl.py<br/>logs, cancel]
    ENG --> RACE[race.py / escalate.py / batch.py]
    SVC --> RT[routing/<br/>pools, router, weights, load, costmodel]
    ENG --> RT
    RT --> PR[providers/<br/>one class per CLI, registry]
    ENG --> WS[workspace.py<br/>git worktrees, verification]
    PR --> PROC[core/process.py<br/>native exe, stdin prompt, Job Objects]
    WS --> PROC
    ENG --> ST[(core/state.py<br/>SQLite: runs, meta, steps, events, quota)]
    CTL --> ST
```

## Layers

| Layer | Modules | Responsibility |
|---|---|---|
| Entry | `cli.py`, `__main__.py` | Parse flags, read stdin, print, exit codes. All output goes through `core/terminal.guarded()`, which strips escape, control, bidi and invisible characters. |
| Application | `application/projects.py`, `application/runs.py`, `application/interaction.py`, `application/monitoring.py` | The shared entry for the CLI, the window (E) and the MCP server (F): a `Project` (folder + profile → its settings, independent of the process directory) and the run-like operations (`run`, `resume`, `estimate_run`, `run_race`, `run_escalation`, `run_batch`). They take plain values and `Hooks` (progress, confirm, plan gate, repair note), refuse nested calls themselves, return the engines' reports and never print. `monitoring` serves any run in the shared state, also one another process started: `snapshot` (status, steps, parent, children, branch, worktree, commit), `events_since` (pages with a cursor; the status is read before the events, so a final status with no more pages means the log is complete), `recent` and `request_cancel` (sets the flag and returns at once; never kills a process). |
| Operations | `service.py`, `autoroute.py`, `modes/council.py`, `modes/review.py` | One-shot operations: `ask`, `council` (independent answers + synthesis), `review` (blind critic of another vendor). |
| Run engine | `modes/run.py`, `modes/pipelines.py` | `RunEngine` executes a mode (data: ordered step kinds) in an isolated worktree: plan, implement, verify, review, repair rounds, handoff, commit. Checkpoints every step for `--resume`. |
| Run strategies | `race.py`, `escalate.py`, `batch.py` | Several engine runs around one task (race, escalation ladder) or many tasks (batch), linked to a parent run. |
| Control | `runctl.py`, `core/owner.py`, `history.py` | `logs` (run events), `cancel` (cooperative flag, then a forced stop only of the verified owner process, never of a long-lived host marked by `application/host.py`), `history`. |
| Routing | `routing/*`, `roles.py`, `estimate.py` | Quota pools per vendor plan, tier lists, strategies, scoring with explanations, load of parallel runs, cost estimates. Never routes outside the user's plan (ADR 0002). |
| Providers | `providers/*` | One `Provider` subclass per CLI: argv, access levels (read-only / workspace-write), output parsing, quota and auth status. Registered in `providers/registry.py`. |
| Core | `core/process.py`, `core/winjob.py`, `core/env.py`, `core/config.py`, `core/state.py`, `core/progress.py`, `core/terminal.py` | Safe process launch, child environment allowlist, layered config, SQLite state, progress reporting, terminal safety. |
| Text to agents | `prompts.py`, `schemas.py` | Untrusted text goes into `BEGIN-DATA` blocks with invisible characters removed; structured answers are validated against JSON schemas (ADR 0005). |

## A verify-first run

1. `RunEngine.run` picks roles (planner, worker, critic of another vendor) through the router.
2. `_start` records the run (owner PID + start time, parent for race/escalate) and creates a
   git worktree on a new `orchestra/<id>-<slug>` branch. The worktree's git admin directory
   is found from the repository side and pinned: the agent may rewrite the `.git` file in
   its tree, the controller never follows it.
3. `_execute` runs the steps under `_cancellable`: a watcher polls the cancel flag (own or
   parent's) every second; a cancel stops the task, which closes the agent's Job Object.
4. Steps are checkpointed in `run_steps`; progress lines go to `run_events` (`orchestra logs`).
5. Verification commands come only from the user's config or autodetection of root markers;
   tools shipped in the repository are never run. Tests decide; claims count for nothing.
6. Failing tests or blocking findings start repair rounds; a stuck worker hands off once.
7. Only the controller commits, on the run's branch. The user merges.

## Interaction points

`RunEngine` awaits a `Decider` (`modes/decisions.py`) wherever a person takes part:
`confirm(Confirmation)` before the worker edits, before agent-written code runs and before
the commit; `approve_plan(PlanReview)` at the plan gate; `repair_note(RepairPrompt)` before
a repair round. Each request carries the run id and what it is about (action, role, worktree
or branch; the plan with its revision number), so a window can show it as a card and answer
later, and a late answer to an older plan can be told apart. Three flags (`confirms`,
`gates_plan`, `takes_notes`) say which points exist; a point that is off is passed.

| Decider | Used by | Behaviour |
|---|---|---|
| `CallbackDecider` | CLI (`--confirm`, `--approve-plan`) | Wraps the blocking terminal prompts and runs them on a daemon thread (`ask_person`), so the cancel watcher and parallel runs keep going; a `None` callback turns its point off. |
| `NoOperator(allow)` | MCP server (phase F) | Nobody to ask: read-only work runs; edits, running agent code and the commit are refused unless the host allows them per project; no plan gate, no notes; never waits. |
| `Restricted(inner)` | race (no notes), batch (no gate, no notes) | Turns the plan gate or notes off, never confirmations, so batching cannot skip a host policy. |

A cancel (`orchestra cancel`) ends a wait for any decision at once.

## Events

The engine publishes typed payloads (`events.py`) as a run goes: `RunStarted` (also for
race and escalation parents), `StepChanged`, `Line` (the same text as `orchestra logs`),
`Activity` (an agent's short step), `DecisionAsked` / `DecisionClosed` (paired by
`request_id`; a wait ended by a cancel closes as `cancelled`) and `RunFinished`. A host
passes `Hooks.on_event`; each payload arrives in an `Envelope` with the operation id
(known before any run id, also for batches), a gap-free sequence number, the time and the
batch task index. A failing host never breaks the run. These events live only in the
process that runs the operation; anything missed, or a run of another process, is read
through `application/monitoring.py`.

## State

One SQLite database (WAL) per user: `runs`, `run_meta` (key/value per run), `run_steps`,
`run_events`, `attempts`, `quota_windows`, `cost_samples`. Migrations are ordered scripts
applied under the write lock (`PRAGMA user_version`).

## Extension points

- **A new agent CLI:** one `Provider` subclass registered in `providers/registry.py`.
- **A new workflow:** a mode in `[modes]` of the user config (data, no code).
- **A new strategy or tier:** `[routing]` in the config.
- **Decisions in the ADRs:** `docs/adr/` — read them before changing invariants.
