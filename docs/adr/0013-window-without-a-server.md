# ADR 0013 — A desktop window with no server and no port

- Status: accepted (2026-12-17)
- Extends: [ADR 0012](0012-parallel-runs-and-run-control.md) (long-lived host)
- Keeps: invariant 7 (local, human-supervised runs; no daemon or server mode)

## Context
Phase 14 (E) gives people who do not live in a terminal a window: pick a project folder,
type a task, press Ask, Council, Review, Fix or Build feature, watch the agents, answer
their questions, read the diff and merge the branch. The window must not add a second
implementation of anything, must not open a port (a local web server would be reachable
by every process and, through DNS rebinding, by web pages), and must not let text that
agents wrote act on the machine.

## Decision

### Shape
- `orchestra app` (and the `orchestra-app` launcher, which has no console) opens a
  pywebview window drawn by the WebView2 runtime that ships with Windows 11. pywebview is
  the optional extra `[app]`; only `gui/window.py` imports it.
- The page is one inline HTML string (`gui/page.py`): pywebview would start a local HTTP
  server for a page loaded from a relative path, so none is loaded from disk. JavaScript
  calls Python through pywebview's `js_api` (`gui/bridge.py`): in-process messages, no
  socket. `orchestra app --self-check` opens the window hidden and proves the round trip.
- The bridge calls the application layer the CLI uses (`application.runs`, `queries`,
  `status`, `monitoring`, `branches`). New shared operations were added there, not in the
  window: `queries.ask/council/review` (read-only, automatic routing), `status.pools`,
  `branches.diff/merge`. The MCP server (phase F) reuses them.

### Threads and state
- pywebview runs each bridge call on its own thread. Long work runs as an *operation* on
  one background asyncio loop (`gui/host.py`); the call returns its id at once.
- The page pulls: `poll(cursor)` a few times a second returns new events, open questions
  and operation states. No `evaluate_js` from worker threads, and a page that missed a
  poll loses nothing (events are numbered; the host keeps the last 5000).
- Each read opens its own state store (a SQLite connection belongs to its thread).
- The window process calls `become_host()`: `orchestra cancel` from a terminal asks its
  runs to stop and never kills the window (ADR 0012). The window stops a run with the
  same cancel flag; an operation without a run yet (a plain question) is cancelled on the
  loop, and `autoroute.run_routed` then records it as `cancelled`.
- Closing the window stops every running operation, waits up to 10 s, cancels pending
  reads (their child processes go with them) and marks this process's open runs
  `cancelled`. Nothing keeps running in the background.

### People decide
- `WindowDecider` turns the engine's questions into cards: allow or refuse edits, checks
  and the commit (on by default, a checkbox turns them off like running without
  `--confirm`), and the plan gate for modes that plan (Build feature). Each card has its
  own id; the first click wins and a late click on a closed card is refused, so an answer
  can never reach the next question.
- Merge is the one action that writes to the person's checkout. `branches.merge` refuses
  unless the run is `done` with a commit, the branch still exists, the checkout is clean
  and on a branch, and that branch is the one the person agreed to in the confirmation
  (it moved: refused). It makes a `--no-ff` merge commit, undoes a conflict with
  `git merge --abort`, records `merged` in the run's meta and never pushes. The
  repository's own git hooks run, as on a manual merge.

### Agent text in a browser engine
- The page's Content Security Policy allows exactly its own script and style by SHA-256
  and nothing else: no other or inline script, no `eval`, no network (`connect-src
  'none'`), no frames, no forms, no base URL.
- Every value from Python is shown with `textContent`; the script never parses HTML (a
  unit test scans it for `innerHTML`, `eval` and the like). Python also strips escape,
  control and bidi characters (`core/terminal.block`) so a copied log is clean too.
- The bridge has methods only; all state is in `_` attributes, which pywebview does not
  expose. Every method returns `{ok, …}` and never raises into the page.

## Consequences
- The window needs the WebView2 runtime; `orchestra doctor` reports it (and pywebview)
  once the extra is installed. Other systems need pywebview's GTK or Qt backend; the
  window is built and tested for Windows first.
- `install.ps1` installs the extra and adds desktop and Start menu shortcuts unless
  `-NoApp` is given.
- The window shows only what the shared operations return; anything new it needs is first
  added to the application layer, with tests there.
- Repair notes, races, escalation and batches stay CLI-only for now; the window starts
  single runs (`fix`, `auto`) and read-only questions.

## Addendum (phase 18)
- **Checked merge:** `merge(runs)` starts an operation of `application.mergequeue`: the merged code
  is checked in a clean worktree, then a card asks, and a second one if the result is not proven.
- **Lazy result fetching:** `poll(cursor)` returns operation states with `has_result` and
  omits finished payloads. The page fetches each finished result once via `result(op)`
  and retries on the next poll if that fetch fails.
- **Window cockpit actions:** the window now exposes Race, Escalation, Multiple tasks,
  Resume (only where `application.runs.can_resume` allows it) and Estimate (read-only,
  invokes no agent). All delegate through `application.runs` (`run_race`,
  `run_escalation`, `run_batch`, `resume`, `estimate_run`, `estimate_race`,
  `estimate_escalation`, `estimate_batch`, `parse_batch_text`). Questions from races and
  batches are tagged with the asking agent or task index; risky changes are always asked.
- **Race comparison and human override:** `race.py` records decision metadata (`reason`,
  `judge`, `excluded`, `notes`, and per-racer `diff.stat` / `race.notes` / `race.risks`).
  `application.races.compare` renders past and fresh races side by side (older races
  without these fields show "no data"). `application.races.choose` lets a person switch
  the winner of a finished, unmerged race to another finished participant whose branch
  still points at its checked commit: it sets `decided_by = "person"`, keeps the previous
  winner and decision separately, and leaves `proof` unchanged so merging an unproven
  result still asks for the second confirmation (ADR 0015).
