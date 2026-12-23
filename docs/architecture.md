# Architecture

ai-orchestra is a local command-line controller. It never talks to a model API: it starts
the vendors' own CLIs (`claude`, `codex`, `agy`, `copilot`, `opencode`) as child
processes, each running its own agent loop on the user's own login (ADR 0001, 0011). The
controller decides **who** works, **where** and **when it is done**; the agents decide how.

```mermaid
flowchart TB
    CLI[cli.py<br/>argparse, terminal I/O, exit codes] --> APP[application/<br/>runs, queries, status, monitoring, branches, mergequeue, passport]
    GUI[gui/<br/>pywebview window, js_api bridge, host loop] --> APP
    MCP[mcp/<br/>stdio MCP server: ask, council, review, *_start/run_result, read-only tools] --> APP
    APP --> SVC[service.py / autoroute.py<br/>ask, council, review]
    APP --> ENG
    CLI --> SVC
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
| Window | `gui/window.py`, `gui/bridge.py`, `gui/host.py`, `gui/page.py`, `gui/views.py`, `gui/assets/` | `orchestra app` (ADR 0013): a pywebview window with one inline page, a strict CSP and a `js_api` bridge; no server, no port. Long work runs as operations on a background asyncio loop; the page polls for events and question cards. |
| MCP server | `mcp/server.py`, `mcp/tools.py` | `orchestra mcp` (ADR 0014): the official MCP SDK over stdio, started by the client for one session. `tools` are plain async functions on the application layer (folder → `Project` → settings; `gui.views` cleans agent text); `server` registers 12 tools (`ask`, `council`, `review`, `council_start`, `review_start`, `run_result`, `status`, `route`, `history`, `run_log`, `run_diff`, `estimate`) with read-only annotations, turns `OrchestraError` into tool errors and agent steps into progress notifications. Server lifespan cancels tracked background runs on close, and read tools reap runs of exited owners. Only `server` imports `mcp`. |
| Application | `application/projects.py`, `application/runs.py`, `application/queries.py`, `application/status.py`, `application/branches.py`, `application/interaction.py`, `application/monitoring.py` | The shared entry for the CLI, the window (E) and the MCP server (F): a `Project` (folder + profile → its settings, independent of the process directory) and the run-like operations (`run`, `resume`, `estimate_run`, `run_race`, `run_escalation`, `run_batch`). They take plain values and `Hooks` (progress, confirm, plan gate, repair note), refuse nested calls themselves, return the engines' reports and never print. `monitoring` serves any run in the shared state, also one another process started: `snapshot` (status, steps, parent, children, branch, worktree, commit), `events_since` (pages with a cursor; the status is read before the events, so a final status with no more pages means the log is complete), `recent`, `request_cancel` (sets the flag and returns at once; never kills a process) and `reap_dead` (marks a run cancelled when its owner PID + start token exited). `queries` runs read-only `ask`, `council` and `review` with automatic routing (plus `prepare_*`/`run_*_for` helpers for run-bound MCP jobs), `status.pools` judges every quota pool as routing does, and `branches` shows a run's diff and merges its branch under guards (done, clean checkout, agreed target, conflicts undone, never pushed). `mergequeue` merges several runs one by one outside the checkout, checks the merged code and moves the branch after a yes; `passport` renders a run for a pull request from its record (`evidence.py`). |
| Operations | `service.py`, `autoroute.py`, `modes/council.py`, `modes/review.py` | One-shot operations: `ask`, `council` (independent answers + synthesis), `review` (blind critic of another vendor). `modes/common.run_role` asks once more when an agent without native JSON schemas (Copilot, OpenCode) answers in another form. `review` reads the uncommitted changes through a copy of the index, so files git does not track yet are included and the user's index stays as it is; a new secret (`guard.diff_secrets`) stops it before anything is sent. |
| Run engine | `modes/run.py`, `modes/pipelines.py` | `RunEngine` executes a mode (data: ordered step kinds) in an isolated worktree: plan, implement, verify, review, repair rounds, handoff, commit. Checkpoints every step for `--resume`. A failing agent is tried once more or replaced. |
| Checks | `checks.py`, `workspace.py`, `pytest_run.py`, `originals.py`, `project.py` | Verification commands and the folder each runs in, failed tests with traces, the second try for unstable tests, clean worktrees for the old code and the original tests, and the user's `[projects]` profile (setup, files to copy) applied to every worktree (ADR 0015). |
| Run strategies | `race.py`, `escalate.py`, `batch.py` | Several engine runs around one task (race, escalation ladder) or many tasks (batch), linked to a parent run. |
| Control | `runctl.py`, `core/owner.py`, `history.py` | `logs` (run events), `cancel` (cooperative flag, then a forced stop only of the verified owner process, never of a long-lived host marked by `application/host.py`), `history`. |
| Routing | `routing/*`, `roles.py`, `estimate.py` | Quota pools per vendor plan (paid, free, local, key — ADR 0011), tier lists, strategies, scoring with explanations, load of parallel runs, cost estimates. Blocks `blocked_models` and paid-overflow credits while `allow_paid = false` (default); explicit user-only `allow_paid = true` lets an exhausted pool stay usable while `budget` and reserves still block (ADR 0002 addendum). |
| Providers | `providers/*` | One `Provider` subclass per CLI: argv, access levels (read-only / workspace-write), output parsing, quota and auth status. Registered in `providers/registry.py`. `providers/contracts.py` compares the output of the installed CLIs with the recorded one (`doctor --contracts`). |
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
   The test written by a `repro` step is locked (`repro.lock` in `run_meta`: a git tree and
   file names) and written back from git before every check (`workspace.put_back`).
   If green checks follow an edit of older tests or runner settings (`originals.find`), they
   run again in a clean worktree with the originals (`workspace.mixed_tree`, `base_copy`).
   pytest starts through `pytest_run.wrap`, which counts the results outside the worktree.
6. Failing tests or blocking findings start repair rounds; a stuck worker hands off once.
   Before a critic of another vendor sees the diff, new secrets in it need a person's yes
   (`_may_not_show`, per content and critic), else the run stops as in step 7. So does a
   change too large to review. Long lock file changes are cut to line counts and a hint about
   new sources, and the person is told (`diffs.condense`).
7. `guard.check` looks at the exact tree to be committed, read from git's objects: secrets,
   CI, git hooks, agent and editor settings, invisible characters and foreign commits need a
   person's yes (`risky`), else the run stops with its worktree kept (`RunReport.held`).
   So does a file outside a mode that only writes tests or docs (`scope.py`), and a
   reproduction that could not be locked. Only that tree is committed, only by the
   controller, on the run's branch, with every git hook off. The user merges.
8. A finished run records `proof` in `run_meta`: `tests+review`, `tests`, `review`,
   `tests-changed` or `none` (ADR 0015). Only evidence about the final code counts;
   `branches.merge` refuses the last two unless the person agreed to exactly that.

## Interaction points

`RunEngine` awaits a `Decider` (`modes/decisions.py`) wherever a person takes part:
`confirm(Confirmation)` before the worker edits, before agent-written code runs and before
the commit; `approve_plan(PlanReview)` at the plan gate; `repair_note(RepairPrompt)` before
a repair round. Each request carries the run id and what it is about (action, role, worktree
or branch; the plan with its revision number), so a window can show it as a card and answer
later, and a late answer to an older plan can be told apart. Three flags (`confirms`,
`gates_plan`, `takes_notes`) say which points exist; a point that is off is passed.
The exception is `confirm` with the action `risky` (a finding of `guard.py`): it is asked
whatever `confirms` says, and without a person the answer is no.

| Decider | Used by | Behaviour |
|---|---|---|
| `CallbackDecider` | CLI (`--confirm`, `--approve-plan`) | Wraps the blocking terminal prompts and runs them on a daemon thread (`ask_person`), so the cancel watcher and parallel runs keep going; a `None` callback turns its point off, except `risky`, which is then refused. |
| `NoOperator(allow)` | MCP write runs (not exposed yet, ADR 0014) | Nobody to ask: read-only work runs; edits, running agent code and the commit are refused unless the host allows them per project, and risky changes always; no plan gate, no notes; never waits. |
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

## The window

`orchestra app` (ADR 0013) is a long-lived host: one process, one
background asyncio loop, many operations.

```mermaid
sequenceDiagram
    participant Page as page (app.js)
    participant Bridge as gui/bridge.py
    participant Host as gui/host.py loop
    participant App as application layer
    Page->>Bridge: start("fix", task, options)
    Bridge->>Host: submit(work)
    Bridge-->>Page: {op}
    Host->>App: runs.run(..., Hooks(decider=WindowDecider, on_event))
    App-->>Host: events (run, step, activity) and questions
    loop every 400 ms
        Page->>Bridge: poll(cursor)
        Bridge-->>Page: events, open question cards, operations
    end
    Page->>Bridge: answer(card id, "yes")
    Bridge->>Host: resolve the waiting future
    App-->>Host: RunReport
    Page->>Bridge: result(op) / diff(run) / merge(runs)
```

- The page is trusted code; the text in it is not. It is shown with `textContent` only and
  the CSP allows no other script, so a crafted answer cannot reach the bridge.
- Buttons: Ask, Council and Review read the project; Fix (`fix` mode), Build feature
  (`auto` mode, plan gate on), Race, Escalation and Multiple tasks run in worktrees and branches;
  Resume continues a stopped run; Estimate calls no agent. Merge is an operation too: the merge
  queue checks the merged code, then a card asks. `poll` carries states only, the page fetches a
  finished result once. `application/races.py` compares racers and lets a person choose another
  winner, which proves nothing. Confirmation cards for edits,
  checks and the commit are on by default.
- Closing the window stops its operations and marks its open runs `cancelled`.
