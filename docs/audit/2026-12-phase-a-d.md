# Audit of phases 10–13 (A–D) before phase 14 (E)

- Date: 2026-12-17 · branch `phase-13-parallel` at `ee56eb7`
- Baseline: 679 passed, 7 skipped; coverage 94% total; ruff, ruff format, mypy --strict clean.
- Reviewers: Claude Code (invariants, UX, docs, triage), Antigravity Gemini 4 Carbon
  (security + engine, independent), Codex (architecture for GUI/MCP, independent),
  Gemini Deep Research (competitors). Every finding below was checked against the code
  before it was accepted.
- Levels: **P0** bug, security hole or data loss · **P1** wrong behaviour in a real case,
  or blocks extension · **P2** minor.

## Invariants (CLAUDE.md 1–7, ADR 0011) — checked, hold
| Check | Result |
|---|---|
| Every child process goes through `core/process.run_process` | yes: no `subprocess`, `Popen`, `os.system` elsewhere in `src/` |
| Prompts go through stdin, never argv | yes: every provider returns the prompt as stdin bytes (`providers/*.py`) |
| Child env from the `core/env.py` allowlist, keys stripped | yes: providers, git, verify commands, ollama all use `build_child_env` |
| No credential files, keyrings or tokens read | yes: only a docstring names OpenCode's `auth.json` as never read |
| No daemon/server mode | yes |

## Findings
| ID | P | Where | Finding | Failure scenario | Fix (step) | Status |
|---|---|---|---|---|---|---|
| C1 | P0 | `cli.py:591, 696, 707–710, 788–799, 1362, 1477–1487`; `history.py:113` | Agent-written text printed raw (ask answer, council answers and synthesis, review findings, race reason, run step details, research answer; `history.one_line` only collapses spaces) | an answer with `ESC[2K` / `\r` / bidi overrides rewrites or hides lines on the terminal, e.g. hides a finding | one output layer for untrusted text, multi-line aware, used everywhere; scanner test (A.2) | fixed (A.2): `core/terminal.guarded()` wraps stdout/stderr for every command, so any print, today's or future, loses escape/control/bidi characters; `history.one_line` uses `progress.clean` |
| C2 | P1 | `modes/run.py` `_execute`; `cli.py` `main` | Ctrl+C during a run leaves it `running` forever and prints a traceback | `orchestra run …`, Ctrl+C → `history` shows the run running until `orchestra cancel` marks it | on outer cancellation mark the run `cancelled`, re-raise; `main` exits 130 quietly (A.3) | fixed (A.3): `main` catches Ctrl+C, marks every run of this process (`running_owned_by`) cancelled, exit 130 |
| C3 | P1 | `modes/run.py` `plan_only`; `race.py`, `escalate.py` | The shared plan of race/escalate does not watch the cancel flag | `orchestra cancel <race>` while the planner works waits until planning ends | run `plan_only` under the same watcher (A.3) | fixed (A.3): `RunEngine._cancellable` serves both; race/escalate end `cancelled` |
| C4 | P1 | `README.md`, `README.ru.md`, `CHANGELOG.md`, `docs/` | Phase 12–13 commands undocumented (batch, race, escalate, `--approve-plan`, `--estimate`, history, logs, cancel); `docs/architecture.md` referenced by CLAUDE.md but missing; no ADR for race/escalate/handoff/plan gate/cancel; ADR 0007 predates handoff | a user or contributor cannot find the features; design decisions are not recorded | A.7 | fixed: README EN/RU, CHANGELOG (phases 11–13 and the audit), `docs/architecture.md`, ADR 0012, ADR 0007 addendum |
| C5 | P1 | `cli.py` (1975 lines, 21 commands) | Logic and printing mixed; interactive callbacks (`confirm`, `approve_plan`, `repair_note`) are synchronous `input()` calls | the GUI (E) and MCP server (F) cannot reuse commands without a terminal | split into `orchestra/cli/` + data-returning services (A.4, after Codex review) | open |
| C6 | P1 | `workspace.py`, `core/state.py` | No cleanup of finished worktrees and `orchestra/*` branches; `run_events` grows without bound | disk and branch list grow with every run | `orchestra clean`, event retention (A.5) | fixed: `orchestra clean` (list by default, `--yes` removes; own folder and `orchestra/*` branches only; successful branches only with `--branches`) |
| C7 | P1 | `.github/workflows/ci.yml` | Phases 10–13 never ran CI (branches not pushed), so POSIX paths (`core/owner.py` POSIX, SIGTERM handler, POSIX process groups) never executed. (Corrected: the 85% coverage gate already runs on Windows and POSIX.) | a POSIX regression ships unseen | push the phase branch so CI runs on ubuntu + windows | blocked: needs the owner's OK to push |
| C8 | P2 | `cli.py` (`logs`, `cancel`, `history` output) | New command output is English-only, outside the i18n catalog | `--lang ru` user sees mixed languages | move headlines to `i18n.MESSAGES` (A.4) | open |
| C9 | P2 | `modes/run.py` `resume` | Comment says an emptied role "was dropped by a handoff"; since `9b1ed38` handoffs never empty a role, it only covers old databases | misleading for maintainers | reword (A.3) | fixed |
| C11 | P1 | `core/process.py` `run_process` | A cancelled run killed the child tree but never reaped the child | `ResourceWarning: unclosed transport`, pipe handles leak per cancelled agent | after `tree.close()`, wait up to 5 s for the killed child (A.3) | fixed |
| C12 | P2 | `providers/antigravity.py` (read-only) | In read-only mode agy stops for good at its first denied action (an MCP call), so a long review is lost | `orchestra ask --provider antigravity` review ended after 115 s with no answer | expected by policy; say in the prompt or docs that read-only agents must not call MCP or shell; consider a hint | fixed: a `denied` result now prints a hint (read and search only); the timeout hint names `idle_timeout_s` |
| C13 | P1 | `core/config.py:55` (`idle_timeout_s = 300`), `providers/antigravity.py` | agy prints its final answer only at the end; a long answer means minutes of silence, and the idle timeout kills it on the last stretch | the agy review read 69 files, then was killed at 536 s with no output | per-provider idle default that fits agy, or count model "thinking" events as activity; hint says so (open) | fixed: agy idle limit defaults to 1200 s (user file can still change it) |
| K1 | P1 | `core/state.py` `_migrate` | Schema version read before `BEGIN IMMEDIATE` | two processes open an old DB at once → the second re-runs `CREATE TABLE` and fails | re-read the version under the write lock, migrate in one transaction | fixed |
| K2 | P1 | `cli.py` `_loaded`, `_cmd_run`, `_cmd_batch` | `.orchestra.toml` was read from the shell's directory, not from `--cwd` | `orchestra run --cwd X` used the settings of the wrong project | `_project_dir(args)` passes `--cwd` to `load_config` | fixed |
| K3 | P0 | `modes/run.py` `resume`, `core/state.py` | `--resume` did not claim the run: status stayed `cancelled`/`failed`, owner stayed the old process | a resumed run could not be cancelled (`cancel` said "already cancelled") and `history` was wrong; two processes could resume one worktree | `StateStore.claim`: refuse while a live owner runs it, else set `running`, new owner, drop old cancel flag | fixed |
| K4 | P1 | `modes/run.py` `_execute` | Every run cleared its cancel flag on start | a cancel sent while the worktree was being created was lost | only `claim` (resume) clears it | fixed |
| K5 | P2 | `modes/run.py` `_execute` | The run became `cancelled` before its "cancelled" log line was written | `logs --follow` could stop before printing it | write the line first | fixed |
| K6 | P1 (E/F) | `cli.py` callbacks, `modes/run.py` | `confirm`/`approve_plan`/`repair_note` are synchronous: `input()` blocks the event loop, cancel watcher included; a missing callback means "allowed" | GUI needs async answers with request ids; MCP needs an explicit host policy that refuses edits/commits by default | async decision interface + CLI adapter + no-operator policy (A.4) | fixed: `modes/decisions.py` `Decider` with typed requests (run id, action, target, plan revision); `CallbackDecider` for the terminal; `application/interaction.py` `NoOperator` refuses edits/verify/commit unless allowed; `Restricted` never drops confirmations |
| K7 | P1 (E/F) | `cli.py` (`_cmd_run`, race/escalate/batch wiring), `service.py` | Operation assembly (scenario choice, overrides, providers, engine) lives in CLI handlers; nested-run guard only in `cli.main` | GUI/MCP would duplicate it or bypass the recursion guard | `orchestra/application/` with typed requests and async operations; guard moves there (A.4) | fixed: `application/projects.py` + `application/runs.py` (A.4 steps 1–2); every operation refuses nested calls itself |
| K8 | P1 (E/F) | `core/state.py`, `runctl.py` | Events are strings; no typed snapshot; SQLite on the loop thread; forced cancel would kill a long-lived GUI/MCP host with unrelated work | `snapshot`/`events_since` API, typed event envelope, per-thread connections, "long-lived owner" flag that disables the forced kill (A.4 / phase E) | partly: `application/monitoring.py` snapshot/events_since/request_cancel (step 4); typed events with an envelope in `events.py` (step 5); `owner.host` mark: `cancel` never kills a window or MCP host, even with `--force` (step 8). Per-thread SQLite connections are the host's rule (documented in `monitoring.py`) |
| R1 | P0 | `modes/run.py` `_run_steps` | `--resume` after a stop inside the repair loop skipped verify/review (checkpointed `done`, results only in memory) and committed failing code as `done` | run fails tests, stops (cancel/quota) in repair, `--resume` → commit of broken code | a resumed run verifies (and reviews) again before repair/commit | fixed (test `test_resume_checks_again_before_it_commits`) |
| R2 | P0 | `workspace.py` git calls in the worktree | The worktree's `.git` is a plain file the agent can rewrite (`gitdir:` → fake dir with `core.fsmonitor`); the controller's `git diff/add` then runs a command on the host, before any `--confirm` | prompt-injected worker swaps `.git` → host command on next diff | pin `--git-dir`/`--work-tree` from creation time, `-c core.fsmonitor=false`, hooks off for controller git | fixed: controller git in the worktree uses the admin dir found from the repository side (`worktree_gitdir`), `--work-tree`, `core.fsmonitor=false` (test `test_the_controller_ignores_a_rewritten_dot_git`) |
| R3 | P0 (POSIX) | `core/owner.py`, `core/process.py` | Forced cancel on POSIX sends SIGTERM to orchestra only; agents run in their own sessions and survive as orphans | `orchestra cancel` on Linux leaves `claude`/`codex` editing and spending quota | SIGTERM handler in `cli.main` → normal cancellation (process groups killed) | fixed: SIGTERM is handled as Ctrl+C on POSIX (not run on POSIX CI yet, see C7) |
| R4 | P1 | `modes/run.py` `_start`/`_execute` | An `OrchestraError` outside the step loop (`create_workspace`, a declined `--confirm` in repair, commit) leaves the run `running` | `--confirm`, answer "n" in a repair round → exit 2, run stays running | mark the run failed on such errors | fixed: `_close_if_open` closes the run `failed` after any error in `_start`/`resume` |
| R5 | P1 | `modes/run.py` `_repair_loop` | After a failed repair round and a handoff, verify/review ran before the new worker changed anything | quota stop in repair → handoff → checks of unchanged code; a failing new critic could clear blocking findings | `continue` after the handoff | fixed |
| R6 | P1 | `modes/run.py` `resume`, `StateStore.claim` | `--resume` accepted race/escalate parent ids and finished (`done`) runs | `run --resume <race_id>` → `KeyError: 'planner'`, run left `running` | allow only `run:` runs that are not `done` | fixed: refused before anything changes |
| R7 | P1 | `modes/run.py` | `--resume --approve-plan` skipped the gate when the plan step was checkpointed without approval | the worker edits without the approval the user asked for | ask for the stored plan when `plan.approved` is missing | fixed: `_plan(start=…)` gates the stored plan; a shared plan approved under its race/ladder is not asked again |
| R8 | P1 | `cli.py` callbacks | `input()` in the event loop freezes the cancel watcher | `cancel` while a run waits at `--approve-plan` → forced kill after 15 s | async decisions (K6, A.4) | fixed: person prompts run on a daemon thread (`ask_person`); the cancel watcher keeps running and a cancel ends the wait at once |
| R9 | P1 | `runctl.py` `_force` | A forced cancel of one batch task kills the whole batch process | `cancel <task> --wait 0` in `batch --parallel 4` | refuse the kill while the owner runs other runs unless `--force` | fixed: `cancel --force` |
| R10 | P1 | `race.py`, `escalate.py` | The judge call and the start of each racer/rung do not check the cancel flag | cancel during judging → race still `done` | check before each start and after `_decide` | fixed (judge call itself still not interrupted; its result is discarded) |
| R11 | P1 (POSIX) | `core/owner.py` | No start token on macOS; Linux zombies count as alive | Ctrl+C on macOS leaves runs `running`; `cancel` times out | track runs started here in memory; skip `Z` state | fixed: zombies count as gone; Ctrl+C also closes runs this process started (per database), token or not; macOS start time still unread (forced cancel there needs a manual stop) |
| R12 | P1 | `workspace.py` autodetect | Maven/Gradle on Windows are `.cmd`/`.bat` scripts, which `run_process` refuses | Java repo without `--verify` → verify always fails | launch via `java` + launcher jar, or skip autodetect with a hint | fixed: autodetected only when a native `mvn.exe`/`gradle.exe` is on PATH; otherwise the check is skipped with the existing hint to set `[verify] commands` |
| R13 | P1 | `modes/run.py` `_worktree_lock`, `autoroute.py` cost samples | Two processes on one repo race on `git worktree add`; Claude cost samples mix parallel calls | `.git/config.lock` error; skewed cost estimate | cross-process lock or retry; skip ambiguous samples | partly fixed: `git worktree add` retries while another process holds a git lock (test reproduces `cannot lock ref`); cost-sample skew left open (P2) |
| R14 | P2 | `prompts.py`, `core/terminal.py`, `core/progress.py` | Unicode Tags (U+E0000–E007F) and variation selectors are not stripped | invisible "ASCII smuggling" text reaches prompts and the screen | add the ranges | fixed: tags, variation selectors and zero-width characters stripped in prompts, terminal output and progress |
| R15 | P2 | `modes/run.py`, `cli.py` `_print_batch` | `fixes` is saved before the round runs; batch summary ignores `cancelled` | a cancel burns a repair round; summary miscounts | save after the round; count `cancelled` | fixed |
| C10 | P2 | `cli.py` `_cmd_cancel` | `cancel` on a finished run exits 1 | scripts may read it as a failure | document the exit codes (A.7) | fixed: exit codes of `cancel` documented in CHANGELOG |

## Follow-up review of the fixes
- Security review of `aa74d5d` flagged that `worktree_gitdir` resolved the agent-controlled
  `.git` (a link could point at another worktree). Fixed: only the controller-made folder is
  resolved, the match must be unique (fail closed), and the admin dir found at creation is
  stored in run meta (`gitdir`) and reused by `--resume`.

## Independent reviews
- Antigravity (Gemini 4 Carbon): `E:\Projects\ai-orchestra-audit\agy-review.md` — done on the 3rd try (577 s; see C12, C13); R1–R15 above. R1, R5 checked and fixed; the rest checked by reading the code cited, fixes pending
- Codex: `E:\Projects\ai-orchestra-audit\codex-review.md` — done (274 s); K1–K8 above, each checked in the code
- Competitors (Gemini Deep Research, 20 products): full text in
  `E:\Projects\ai-orchestra-audit\gemini-competitors.md`. AI-generated research: the
  items below are leads; each must be checked at its primary source before it drives code.

## Live smoke (A.8, 2026-12-17) — real CLIs on a throwaway repository
Agents: Antigravity `gemini-4-hydrogen-medium` (planner, worker), Claude `sonnet@low`
(critic); Codex disabled to spare the owner's ChatGPT quota. Cost: under 1% of the
Gemini window per run.

| Run | What | Result |
|---|---|---|
| 102 | `run` | plan failed in 19 s: agy called an MCP tool of the user's context-mode plugin, was refused and ended with no answer → **L2** |
| 103 | `run` after the L2 fix | plan, edit, review worked; verification failed because the system Python on PATH has no pytest, and the worker was sent to repair it → **L3** |
| 104 | `run` | **done**: plan → edit → tests passed → review 0 findings → commit on its branch (2 min) |
| 105 | `run`, then `orchestra cancel` from another process | **cancelled in 1.8 s**, worktree kept, no `agy.exe` left; `logs` showed the live steps |
| 105 | `run --resume 105` | **done** from the checkpoint; tests failed, the critic flagged it, one repair round fixed it |

| ID | P | Finding | Status |
|---|---|---|---|
| L1 | P2 | After a 5-hour reset, Claude's window shows 0% until a new call refreshes it (it was ~35% used), and Claude has no cost samples yet (`cost … ?`) | open: the router may over-rate Claude right after a reset |
| L2 | P1 | agy ends its turn with no answer at its first refused action; a user plugin whose rule says "use my MCP tools" made every read-only agy step fail | fixed: read-only agy prompts start with the tools it may use (`READ_ONLY_NOTE`) |
| L3 | P1 | A verification command whose test runner is missing ("No module named pytest") counted as failing tests: repair rounds were wasted, and in `fix` mode it would pass for a reproduced bug | fixed: `VerifyResult.broken` stops the run with a hint |
| L4 | P2 | One full suite run (A.4 step 8) failed `test_terminal.py::test_invisible_unicode_tags_are_dropped_everywhere`, which is pure string code; the test passed alone, in its file range and in the next full run (742 passed). Most likely an unraisable warning (an SQLite connection or thread finalised by GC) that pytest pinned on whichever test was running | open: on the next occurrence keep the full output (`pytest -q -rfE`) to find the leaking test |

## Competitors (Gemini Deep Research, 2026-12-17) — leads, not yet verified

**Unique to ai-orchestra (no competitor documents them together):** routing by the
remaining quota of each subscription with a cost estimate before the start; escalation
to a stronger model only when the tests fail; a fully automatic race of different
vendors' CLIs decided by tests and a blind judge; one local verify-first loop with a
cross-vendor critic and handoff of a stuck task, without API keys. Each piece alone exists
somewhere (plan gates, best-of-n with a human judge, quota meters, cross-model review).

**Common elsewhere, missing here:** a GUI with session board and diff inspector (phase E);
MCP (phase F); worktree environment setup (`.env`, ports, dependencies — e.g.
`.worktreeinclude`, setup hooks); issue tracker / PR / CI integration; remote or mobile
control; browser preview for UI checks; macOS/Linux as first-class targets; transcript
search; multi-repository tasks.

| ID | P | Lead | Why it matters | Next step |
|---|---|---|---|---|
| G1 | P1 | OpenAI: since December 2026 ChatGPT and Codex share one quota pool | Codex runs from ai-orchestra spend the same allowance as the user's own ChatGPT chats | decided 2026-12-17: `routing.codex_reserve = 0.40` (user file only, like `claude_reserve`) |
| G2 | P1 | Antigravity: Pro/Ultra can spend purchased AI credits ($0.01 each) when the quota runs out | silent paid overflow, against invariant 2 | decided 2026-12-17: per-vendor `allow_paid`, off by default; while off, paid-credit signals block the pool (fails closed if unreadable); ADR 0002 addendum |
| G3 | P1 | Anthropic: plan (May 2026) to bill `claude -p`/Agent SDK from a separate credit pool, paused on 2026-06-15 | if re-enabled, headless runs stop using the subscription | verify; `doctor` should detect and say so |
| G4 | P1 | Worktrees lack untracked files (`.env`) and share ports/test databases | parallel verification fails for infrastructure reasons, which triggers needless escalation | declarative worktree setup (copy list, setup hook) — candidate for phase G |
| G5 | P2 | Parallel branches all start from the same `main` | the second merged branch may conflict or break the build | rebase + re-verify queue before merge — candidate for phase G/H |
| G6 | P2 | Public benchmark against single agents on standard suites | the only external proof of value | phase H |

## Competitors and terms (ChatGPT deep research, 2026-12-17) — leads, not yet verified

Agrees with the Gemini report on what is ours alone: routing by the remaining quota of
several subscriptions with no paid overflow, handoff of a stuck task to another vendor,
a race decided by tests (blind judge only on a tie), escalation only after failed checks,
and the verify-first chain with a cross-vendor critic. Closest products now: Conductor
(Mac, has its own MCP server), OpenHands Agent Canvas, Nimbalyst (successor of Crystal),
OpenCode, crystl, Vibe Kanban; Cursor 2.0 runs up to 8 agents on one prompt but picks no
winner by tests. Already covered here: `ANTHROPIC_API_KEY` taking precedence over the
subscription login — `core/env.py` strips `ANTHROPIC_*` and every `*API_KEY*` from the
child environment.

| ID | P | Lead | Why it matters | Next step |
|---|---|---|---|---|
| G7 | P1 | Antigravity Additional Terms allow the unmodified `agy` as a tool/subagent (`agy -p`, headless, ACP) and forbid using its entitlements or OAuth outside the official runtime | the clearest written permission for our design (invariants 3, 6) | verify the text; cite it in ADR 0011 |
| G8 | P1 | Anthropic Help Center: third-party tools should prefer an API key or linked billing; tools must not "route third-party traffic against subscription limits" | the vendor with the most ambiguous position for subscription orchestration | verify; README note: personal local use of the user's own `claude`, never a service for others; every vendor can be turned off |
| G9 | P1 | Copilot CLI `--max-ai-credits <n>` ends a run at a credit ceiling (**checked locally** in `copilot --help`) | a hard per-run cap instead of only reading usage after the fact | decided 2026-12-17: optional `max_ai_credits` for Copilot (user file only) → `--max-ai-credits`; off by default because it counts the plan's credits too |
| G10 | P2 | Competitors isolate in a VM/container (OpenHands, Cursor, Codex cloud, GitHub) | a worktree separates files, not network, processes or credentials | candidate for phase G: Windows Sandbox / container backend |
| G11 | P2 | Vibe Kanban measured no gain from an o3 critic on SWE-bench and more variance | the cross-vendor critic must be proven, not assumed | phase H benchmark: arms with and without the critic |
| G12 | P2 | Conductor already ships an MCP server for its orchestrator | MCP alone (phase F) is no differentiator | phase E/F: design the window as a race/review cockpit (contenders, tests, diff, critic verdict, quota) and tie MCP to issue/CI → verified PR |
