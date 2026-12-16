# ADR 0007 — Verify-first run engine in isolated worktrees

- Status: accepted (2026-12-13)

## Context
Agents that change code must not touch the user's working tree, must not be trusted on
their word, and must be stoppable and resumable when a quota window runs out. Research
(STORM 2026; Google/MIT agent scaling 2025) shows a central controller with execution
feedback beats uncoordinated agents.

## Decision
- `orchestra run` executes a **mode** — data, not code (`ModeSpec`: ordered step kinds
  `plan · baseline · repro · expect-fail · implement · tests · docs · verify · review ·
  research`). Built-ins: auto, fix, refactor, test, docs, plan, research; users add
  `[modes.<name>]`.
- Writing modes run in a **git worktree on a fresh branch** `orchestra/<run>-<slug>`
  from `HEAD`; only the controller commits there; the user merges.
- **Claims have zero weight**: after every write step the diff must have changed (one
  nudge, then failure); `expect-fail` needs a test that ran and failed (pytest exit 5 /
  "no tests ran" proves nothing); success is decided by the verification commands.
- One worker; a **critic from a different vendor** reviews spec + diff + test log; up to
  `max_fixes` repair rounds fed with the test log and blocking findings.
- **Checkpoints** in SQLite (`run_meta`, `run_steps`): `--resume RUN_ID` skips finished
  steps. `--dry-run` shows steps, routed roles and checks; `--confirm` asks before each
  edit and before the commit.
- Verification commands are user config or flags only (a repository must not choose what
  runs); default: the repository's own `.venv` pytest with the worktree first on
  `PYTHONPATH`. Build by-products (`__pycache__`, caches, `node_modules`) are never
  committed.

- Trust boundary (SECURITY.md): repositories cannot define modes or verification; the
  verification step runs agent-written code on the host inside the worktree, with
  `--confirm` as the human gate.

## Consequences
- Parallel workers on disjoint files are not implemented yet; reviews already run in
  parallel. Sequential single-writer runs are the safe default.
- Live testing drove three guards: lazy-worker detection, the no-tests check, and
  sandboxed commands for Antigravity writers (see docs/providers.md).

## Addendum (phase 13, 2026-12-17)
- Parallel work arrived as separate runs, not parallel writers in one worktree: batch, race
  and escalation each give every agent its own worktree; see [ADR 0012](0012-parallel-runs-and-run-control.md).
- A stuck worker hands the task, once, to a worker of another vendor (`verify.handoff`); the
  critic is never dropped for it.
- `--resume` claims the run and verifies again before it commits; a cancelled run keeps its
  worktree and can be resumed.
