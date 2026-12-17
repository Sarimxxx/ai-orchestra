# ADR 0012 — Parallel runs, escalation, handoff and run control

- Status: accepted (2026-12-17)
- Extends: [ADR 0007](0007-verify-first-run-engine.md)

## Context
Phase 13 (D) lets one task use more than one agent, and lets a person steer and stop runs.
Each feature multiplies quota use or adds a way for agent-written content to reach the host,
so the limits below are part of the decision. The audit of phases 10–13
(`docs/audit/2026-12-phase-a-d.md`) checked them with two independent reviewers.

## Decision

### Several agents on one task
- **Batch** (`orchestra batch`, `run --task … --parallel N`, N ≤ 8): each task is
  an ordinary run in its own worktree. Busy providers rank lower (`routing/load.py`); git
  worktree creation takes turns in a process and retries on another process's git lock.
- **Race** (`run --race a,b[,c]`, 2–4 different vendors): one shared plan, then each racer
  runs without critic and without handoff. Tests pick the winner; a tie goes to a blind judge
  of another vendor that sees the candidates under labels; a bad verdict falls back to the
  racer with fewer repair rounds, then the smaller diff.
  Nothing is merged: the user takes the branch.
- **Escalation** (`run --escalate`): rungs quick → standard → deep from the tier lists only
  (no paid overflow); a rung starts only when the one below failed its tests and gets that
  failure log as data.
- **Handoff** (on by default, `--no-handoff`): after `max_fixes` failing repair rounds, or a
  failed round, the task goes once to a worker of another vendor, preferably one that also
  differs from the critic; otherwise the critic is re-picked from a vendor other than the new
  worker's. If no such critic exists there is no handoff: the review gate is never dropped.

### A person in the loop
- **Plan gate** (`--approve-plan`): the whole plan is shown (cleaned, never shortened, since
  the worker gets all of it); yes, edit (re-plan with the person's note, at most 5 times) or
  no. A shared plan is gated once, under the race or ladder. `--resume` gates a stored plan
  nobody approved. Before each repair round the person may add a note. No terminal means no
  approval. The person's words are plain text in prompts; agent text stays in DATA blocks.

### Run control
- Every run records its **owner**: PID and that process's start time. Runs of a race or
  ladder record their **parent**.
- `orchestra logs RUN_ID [--follow]` reads `run_events`: progress lines and agents' steps.
- `orchestra cancel RUN_ID` sets a flag; the run (and runs whose parent is cancelled) stops
  its task within a second, which closes the agent's Job Object; the run becomes `cancelled`
  and keeps its worktree. Only if it does not stop within `--wait` seconds is the owner
  process killed, and only if PID and start time still match on one handle (a reused PID is
  never hit) and the process runs no other task, unless `--force`. A long-lived host (the
  window, the MCP server) calls `application.host.become_host()`; its runs record
  `owner.host`, and `cancel` then only sets the flag and reports `timeout`, even with
  `--force`: killing the host would end its other runs too. Ctrl+C and, on POSIX,
  SIGTERM mark this process's runs `cancelled`.
- `--resume` claims a run: refused while a live owner runs it, for race/escalate parents and
  for finished runs; it verifies and reviews again before committing, because those results
  lived only in the stopped process.

### Safety around agent output
- Everything the CLI prints passes through `core/terminal.guarded()` (escape, control, bidi,
  tag and zero-width characters removed).
- The controller's git in a worktree uses the admin directory found from the repository
  side, an explicit work tree and `core.fsmonitor=false`; the `.git` file inside the worktree
  belongs to the agent and is never followed.

## Consequences
- A race of N agents costs about N runs of quota; `--estimate` shows it before starting.
- Interaction callbacks are synchronous; a window or MCP server needs an async decision
  interface and a policy for runs without a person (audit K6–K8, R8). Until then a cancel
  that arrives while a run waits at a prompt is applied when the prompt returns, or by the
  forced stop.
- Forced cancel on macOS cannot verify the owner (no start time): it reports a timeout
  instead of killing.
