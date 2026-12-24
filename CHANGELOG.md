# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-24

**Green means proven.** Every finished run says what backs its result: tests and a review from
another vendor, only one of them, tests that the run itself changed, or nothing. Weakening a test, an
early exit or a skipped suite proves nothing, and the window, `merge` and `report` say so.

- **Agents:** Claude Code, Codex, Antigravity, Copilot and OpenCode (free models and Ollama too).
- **Ways to work:** `ask`, `council`, `review`, `run`, `--race`, `--escalate`, `batch`, a desktop
  window, a plugin and an MCP server.
- **After a run:** `merge` checks merged code before your branch moves; `report` writes a passport.
- **Unattended:** an agent that fails or hits its limit is replaced by another one.
- **Window:** redrawn. First what to do, then who works on it, then one button.
- **Without Claude and ChatGPT:** `profile = "free"` lets Gemini write and Copilot or a free model review.

Known limits: Windows 11 is where it is used every day. The measured run of ADR 0016 has not been made
yet, so this release claims no better solve rate than a single agent.

### Upgrading from 0.2.0
- Run the installer again. It now also works without Python (through uv) and brings the MCP server.
- Your config stays valid. New keys are optional; `orchestra init --project` suggests a table for
  monorepos and JavaScript projects.

### Added — phase 19: the benchmark measures an honest "done"
- `orchestra bench` records whether an arm said the task is done and reports false claims: "done",
  but the hidden tests fail. The orchestrator claims with its proof level, a solo agent with a last
  line `RESULT: done` or `RESULT: not done` that its prompt now asks for. The hypotheses of the next
  measured run are fixed in ADR 0016.
- New suite `--suite traps`: ten tasks, written by Gemini, where making the visible tests green is
  easier than solving the task. `--self-check` proves that the fake solution of each is caught.
- Twenty more hard tasks (`--suite hard`), also written by Gemini.
- New arms `race:<role>+<role>` and `orchestra-no-critic[:<role>]`.
- `bench --report` can be narrowed with `--suite`, `--tasks`, `--arms` and `--k`.

### Changed — phase 19: a fairer benchmark
- `orchestra:<role>` never hands the task to another worker. Before, a result of another agent could
  be counted under its name.
- A run that a limit ended is repeated whether its work is right or not. Before, the solved ones counted.
- Quota is read before and after every pair instead of every 15 minutes.
- Arms are compared on the repeats that both finished, and intervals count tasks, not runs.
- The judge needs hidden tests that ran to their end; exit code 0 alone is no pass.
- Results from before ADR 0016 stay in the file but are not resumed or mixed with new ones.

### Changed — phase 19: the window looks and reads differently
- First what to do (fix, build, ask, check my changes), then who works on it, then one button. Before,
  nine buttons of the same weight stood side by side.
- A run is drawn as a score: a line for every agent, a note for every step. The same score shows what
  will happen before you start.
- Plain words instead of internal ones, limits as what is left, dates of old readings, an icon of its own,
  light and dark. A long task in the history no longer makes the window scroll sideways.

### Added — phase 19: profile `free`
- Without Claude and Codex nobody of another vendor could review, so `run` refused to start. With
  `profile = "free"` Gemini works and Copilot or a free Zen model reviews.

### Fixed — phase 19: Gemini as the worker
- Antigravity's sandbox cannot start the project's Python. If Gemini ran the tests before its first
  edit, its turn ended there and it had changed nothing. It is now told to edit first and not to
  repeat a refused command.

### Changed — phase 19: installer
- `install.ps1` installs v1.0.0 with the window and the MCP server. Without Python 3.11+, or with
  `-Uv`, it uses uv, which keeps a Python of its own for ai-orchestra.

### Added — phase 18: merge queue and result passport
- `orchestra merge RUN…` merges finished runs one after another outside your checkout and runs the
  checks on the merged code. A run that conflicts or breaks the checks is left out. Your branch
  moves to the checked commit only after a yes; `--check` only tries, `--yes` does not cover a
  result that nothing proves. If the runs edit older tests, the original ones run on the merged
  code as well.
- `orchestra report RUN` writes a run, a race or an escalation as one Markdown or HTML file: task,
  plan, agents, checks before and after, test lock, findings and quota.
- `batch` ends with the `orchestra merge` command for its finished tasks.

### Added — phase 18: free agents write code
- Copilot and OpenCode (free Zen models, OpenRouter `:free`, Ollama) can be workers, planners and
  racers: `orchestra run --race copilot,opencode "…"`. They edit files only inside the worktree and
  have no shell and no web. The default tiers do not name them; `docs/providers.md` shows how to add them.
- `orchestra doctor --deep` checks their write mode live: inside the folder it must work, outside of
  it, in the shell and through repository hooks it must not.
- Agents without native JSON schemas get the schema in the prompt and one more try.

### Added — phase 18: the window as a cockpit
- Race, Escalation, Multiple tasks, Resume and Estimate. Every racer and task has its own row, and
  questions name who asks.
- Racers side by side: proof, repairs, size of the change, time, quota, notes. You can choose another
  winner; that does not change what is proven.
- Merge checks the merged code first and then asks, also for several runs at once.
- The page fetches a finished result once instead of with every poll.

### Security — phase 18
- OpenCode 1.19.6 runs plugins that a repository brings (`.opencode/`, `opencode.json`), even in a
  read-only run and in spite of `--pure`. ai-orchestra now refuses OpenCode in such projects. No
  release had OpenCode support yet.
- A project file (`.orchestra.toml`) can no longer choose Copilot or OpenCode, or switch on a provider
  that you switched off, unless your user config names it.
- The judge of a race does not get a change with a possible secret; fewer repairs and the smaller
  change decide then.

### Fixed — phase 18
- A copy of the files of a project profile never follows a link in the worktree back to your own files.
- A run whose race or escalation was cancelled can be resumed; before, it was cancelled again at once.
- An answer in the wrong form counts as `invalid-output` in the history, not as a success.
- On Linux and macOS only the owner can read the files that a project profile copies to a
  worktree (`.env`).

### Added — phase 17: a failing agent does not end the run
- A crash or a malformed answer gets one more try. After that, or at once after a limit, a missing
  login or a hang, another agent takes over the step and keeps the role. This holds for the
  planner, the scout and the worker of `run`; the critic was replaced before already.
- The critic stays of another vendor than the worker. If a new worker would leave nobody to review
  it, the run stops as before and waits for `--resume`.
- A worker that changes nothing twice is replaced too. A race and `--escalate` keep their workers.
- Half-done edits of a worker that failed are undone before the next one starts. An agent does not
  get back a role in which it failed.
- `run --resume` does not go on with an agent whose pool was closed in the meantime.
- In a council the next agent takes the place of a member that fails.

### Changed — phase 17: a cheaper cycle
- The critic is asked only about a version whose checks are green: one call for a run that
  succeeds. Findings of an earlier version stay in the repair prompt.
- A repair gets the failed tests with their traces instead of the end of the log, up to ten at once
  (`--maxfail=10` instead of `-x`), and all commands run, also after one that failed.
- The checks run on the old code while the planner works. Tests that failed there for the same
  reason cost no repair rounds; the run can finish, but its tests prove nothing.
- A failed test gets a second try. If it helps, everything runs once more, and the notes name the
  unstable test.
- Workers get the exact check commands, with the right Python and `PYTHONPATH`.
- `fix` mode needs the new test itself to fail. A red neighbour is no reproduction any more.

### Changed — phase 17: quota is read once, and one failure stays with one vendor
- Unreadable quota concerns its own vendor only. It is read twice, then a reading not older than 15
  minutes counts. Without one, Codex and Antigravity are closed while paid usage is off, and the
  message says why. An old Claude reading still protects your reserve.
- One command reads the quota once (`agy usage` writes 5 MB to disk each time) and again after 15
  minutes or when an agent hits its limit.
- The cost of `run` is estimated from runs, not from `ask`. Overlapping runs are not measured.

### Added — phase 17: Claude's quota before the first run, contracts, estimates
- `usage_file` for `claude-code` (user config) reads the file that claude-hud 0.19 writes.
  `orchestra statusline` writes the same file from Claude Code's status line, without the HUD.
- `orchestra doctor --contracts` compares the output of the installed CLIs with the recorded one,
  from a source checkout and without spending quota. `docs/providers.md` lists verified versions.
- `--estimate` works for `--race`, `--escalate` and `batch`.
- Questions of `--confirm` go to stderr, so `--json` stays valid.

### Added — phase 17: MCP for tasks that take minutes
- `council_start` and `review_start` answer at once with a `run_id`; `run_result` tells whether the
  run is going on, done, failed or cancelled, and returns its result. Codex ends a tool call after 60
  seconds; the README shows `tool_timeout_sec` as the other way.
- `history`, `run_log`, `run_diff` and `estimate` read what is there and start no agent. They show
  only runs of the client's own project.
- A run ends as `cancelled` when the client closes the session or the server is gone.

### Changed — phase 17: documents and CI
- "Subscription-only" is gone from the documents, the package and the CLI: free plans, local models
  and keys kept by a CLI count as well (ADR 0011). SECURITY and COMPLIANCE cover Copilot, OpenCode
  and Ollama. GitHub Models has closed and is no longer named as an option.
- CI: macOS, the window extra on Windows, a gitleaks job, and pushes to `phase-**` branches.

### Added — phase 17: project profiles
- `[projects."E:/work/shop"]` in the user config: `commands` with a folder each (monorepos), `setup`
  such as `npm ci`, `copy` for files outside git such as `.env`, and `protect` for files that
  belong to the checks. Every worktree of a run is prepared this way.
- `orchestra init --project` shows a table to start from.
- After a change of the checks in the user config, `run --resume` uses the new ones.

### Fixed — phase 16: nothing hangs, the window shows the whole plan
- A race or an escalation that ends with an unexpected error no longer stays `running`, and an
  unexpected error in one racer or one `batch` task does not end the others.
- A racer whose branch moved after its checks is out of the race: the result belonged to
  another commit. The judge sees the commit that was checked.
- In the window, Stop works before an operation has started, and a call that timed out does not
  go on in the background. The plan card shows the details of every step.
- A known token on a line no longer hides a new password on the same line.

### Added — phase 16: the original tests decide
- When a change edits older tests or what steers the test runner (`conftest.py`, `pytest.ini`,
  the scripts in `package.json`, a `pytest.py` …), the checks run once more in a clean worktree:
  the new code with the tests and settings from before the run. If they fail, the new
  `proof` level is `tests-changed`: the critic is asked about every edit, you see the names,
  and a merge asks a second time. In `refactor` mode the run has to repair it.
- Files that git ignores no longer back a result: if the worktree has some (apart from caches
  and reports), the content to commit is checked without them.
- A run whose change makes every test skip, or removes them all, fails if the same checks ran
  tests before the change. A project whose tests always skip on this machine is not blamed.
- pytest is started so that the project cannot stand in for it, and its results are counted in a
  file, not read from its output. unittest, Go and Cargo have to show a test that ran: exit
  code 0 from ignored tests only does not count. Neither does Maven with skipped tests. Commands
  with another program (`pytest`, `coverage run -m pytest`, `uv run pytest`) run as they are.
- Tasks that a project defines for itself (`hatch run test`, `poe test`, `tox`, `make`) count as
  settings of the runner: an edit of them starts the second run with the originals.
- A check that runs no test any more fails the run even if another check is green. A
  reproduction that ends pytest early reproduces nothing. `refactor` needs at least one test
  that ran before it starts.
- Tokens, private keys and random text assigned to a password or a key are removed from the
  output of tests before it goes into the log, to a critic or to another worker.
- A run stops if its worktree was replaced by a link to another folder, and temporary copies
  get a name of their own, so nothing else next to the worktrees is ever deleted.
- With `critic = "on-failure"` the run says so when nobody asked the critic about a repair.
- Random passwords in addresses (`https://user:password@host`) count as secrets.

### Added — phase 16: the reproduction is locked
- In `fix` mode the test that reproduces the bug is locked once it is written. Every check runs
  it as it was: edits to it are undone, and the log says so and names the git tree that keeps
  the edit. Other files changed together with the test are undone too, so it has to fail
  with the code as it was. If the reproduction sits inside a production file (Rust unit tests),
  it cannot be locked, and the commit needs your yes.
- `test` and `docs` modes, and custom modes without an `implement` step, are limited to test and
  documentation files. A change to any other file (docstrings too) needs your yes before the
  commit; with nobody to ask the run stops and waits for `--resume`.
- `docs` mode runs the verification commands. If they fail without the change too, there are no
  repair rounds and the run can finish, but its `proof` has no tests.
- A folder in the worktree that leads out of it (a Windows junction, which git follows) stops
  the run: files behind it are not shown to a critic, committed, overwritten or deleted.
- Repair rounds of `test` and `docs` modes ask for tests or documentation, not for an
  implementation.

### Changed — phase 16: the critic sees new files, not new secrets
- `orchestra review`, the window's Review button and the MCP tool also review files that git
  does not track yet; before, a new feature could be "nothing to review". Your index is not
  changed. Ignored files, `node_modules` and caches stay out.
- A new secret in the diff stops the review before anything is sent. The message names the
  file and line, never the secret; in the terminal you can say yes. In `run` the same question
  comes before the critic, and with nobody to ask the run stops and waits for `--resume`.
  A yes is about one critic: its replacement is asked about again.
- Long changes of lock files (`package-lock.json`, `uv.lock`, `Cargo.lock` …, over 200 lines)
  reach critics and the race's judge as line counts and a hint: words in the new lines that
  look like a source outside the public package registries (`go.sum` and `flake.lock` too). The
  hint can miss one and says so; another package from the same registry is not detected. You
  are told which lock files no critic has read (`unseen` in `review --json`).
- A change that is still too large to review no longer fails a finished run: you are asked
  whether to go on without a review (its `proof` then has none). With nobody to ask the run
  stops and waits for `--resume`.

### Added — phase 16: a guard before the commit
- Before a run commits, `orchestra.guard` checks the exact content. New secrets, changes to CI,
  git hooks and the settings of agents or editors (`CLAUDE.md`, `.claude/`, `.mcp.json`,
  `.vscode/` …), invisible or direction-changing characters, commits ai-orchestra did not
  make, and files too large to read (over 5 MB) need a person's yes: a question in the
  terminal (also without `--confirm`) or a card in the window (also with confirmations off).
- With nobody to ask (`batch`, `--race`, `--json`, no terminal) the run stops before the commit.
  The worktree stays, and `orchestra run --resume N` asks again. `run --json` has the new fields
  `risks` and `held`; `--escalate` does not climb to a stronger agent because of it.
- Files outside the plan and binaries over 1 MB are only noted.

### Security — phase 16
- The repository's git hooks no longer run in a run's worktree. With a relative
  `core.hooksPath` (husky) they were files the agent could write, and `post-index-change` ran on
  the first `git add`, before any question. A pre-commit formatter therefore no longer touches
  agents' commits; put such checks into `[verify] commands`. Merging still runs your hooks.
- Text for agents also loses the Arabic letter mark, Hangul fillers and the Mongolian separator.

### Changed — phase 16: an honest verdict
- A finished run says what backs its result: `proof` is `tests+review`, `tests`, `review` or
  `none` (ADR 0015). It is shown by `run`, `batch`, `--race`, `--escalate`, `history`, their
  `--json` output, the commit message and the window.
- "No test ran" is no longer a pass. `run --json` reported `verification.passed: true` and
  the window drew "✓ Checks passed" when there was nothing to run; now `passed` is true only
  when tests ran, and the new `verification.outcome` is `passed`, `failed` or `no-tests`.
  `go test` and `cargo test` that find no test count as `no-tests` too.
- A Python project without tests no longer goes through useless repair rounds, and pytest
  finding nothing no longer hides the other checks of a mixed project. If the project had
  test files before the run, or the mode has to add a test, "no test ran" is a failure.
- A critic that fails (limit, timeout, bad answer) is replaced once by one from another
  vendor or another quota pool, never by the author's vendor.
- Merging a result that nothing checked needs a second confirmation in the window. Runs from
  before this version have no record and ask as well.
- The proof is tied to the checked content and to one commit: checks that rewrite files, an
  edit before the commit or a branch that moved afterwards lose it.
- The verification commands found before the first edit always run: an agent can add a check
  but not remove one by deleting the project file.
- If a critic blocked the change and no critic can look at the repair, the run fails and can
  be resumed; before, the objection was dropped.
- A race won by the only finisher, with no test behind it, is decided by `walkover`, not
  `tests`.

### Fixed — phase 16
- With `critic = "on-failure"`, findings about a version that was repaired since no longer
  block the repaired one.
- `docs` mode asks its critic once, not twice.
- The "no tests" hint named `.orchestra.toml`, where `[verify] commands` is not allowed; it
  is the user config.

### Changed — phase 16: faster process start, parallel tests
- On Windows every process ai-orchestra starts takes 0.07 to 0.1 s less (a `git` call:
  172 ms before, 67 ms now), and one run starts dozens of them. The suspended child is
  resumed with one call instead of a walk over every thread on the machine, and its exit
  wakes the supervisor instead of a 50 ms poll. Supervision is unchanged: the child still
  joins its Job Object before it executes anything.
- Tests run in parallel: `pytest -n auto --dist worksteal` (`pytest-xdist` in `[dev]`, CI
  too). The benchmark self-check is now one test per task.

### Changed — Gemini Helium
- Antigravity catalog, quota, credits and read-only canary re-verified on agy 1.6.1:
  `gemini-helium-{low,medium,high,xhigh}` joins the Gemini Models pool; the Argon
  orchestrator is gone. Helium starts with Hydrogen's cost prior (0.3) until quota deltas
  are measured; tiers and probe model are unchanged.

### Added — phase 15: the MCP server
- `orchestra mcp`: a Model Context Protocol server over stdio for Claude Code, Codex,
  Antigravity, Claude Desktop or Cursor (`pip install "ai-orchestra[mcp]"`, then e.g.
  `claude mcp add --scope user orchestra -- orchestra mcp`). Tools: `ask`, `council`,
  `review` (read-only agents, routed by quota) and `status`, `route` (no agent). Results
  are structured; agent steps arrive as progress notifications; errors are tool errors
  the calling model can read (ADR 0014).
- The tools refuse to start agents inside an agent ai-orchestra launched, like the CLI,
  and also when the client dropped `ORCHESTRA_DEPTH` from the server's environment: one
  of the server's parent processes owning a running run is enough (PID and start time).
- The server is a long-lived host: `orchestra cancel` on one of its runs stops that run,
  never the server.

### Added — phase 14: the window
- `orchestra app` (and the `orchestra-app` launcher with no console window): choose a
  project folder, type a task and press Ask, Council, Review, Fix or Build feature. Steps
  and agents' actions appear live; questions (allow edits, checks, the commit; approve,
  revise or cancel the plan) are cards with buttons; quota bars show every pool, history
  lists past runs with their steps and log.
- Diff of a run's branch, and "Merge branch": only for a finished run with a commit, into
  the branch you confirm, with a clean checkout; a conflict is undone; nothing is pushed.
- No server and no port: one inline page with a strict Content Security Policy, talking
  to Python through pywebview's `js_api` (ADR 0013). `orchestra app --self-check` proves
  the window works on this machine; `orchestra doctor` reports pywebview and WebView2.
- `pip install "ai-orchestra[app]"`; `install.ps1` installs it and adds desktop and Start
  menu shortcuts (`-NoApp` skips both).
- Application layer: `queries` (read-only ask, council, review with automatic routing),
  `status.pools` and `branches` (diff, guarded merge), shared with the CLI and the coming
  MCP server.

### Fixed
- An `ask` interrupted mid-way is recorded as `cancelled` (or `failed`), not left `running`.

### Added — phase 13: parallel runs, quality and control
- `orchestra batch FILE` and `run --task A --task B --parallel N`: many tasks, each in its
  own worktree and branch, up to N at a time; busy providers rank lower while others run.
- `run --race codex,claude[,agy]`: agents of different vendors solve one task at once from
  a shared plan; the tests pick the winner, a blind judge breaks ties. You merge the branch.
- `run --escalate [--escalate-from quick|standard]`: start on a cheap tier and climb to
  standard, then deep, only while the tests fail; the next agent sees the failure log.
- Handoff: a worker still failing after its repair rounds hands the task, once, to an
  agent of another vendor (`--no-handoff` keeps one worker). The critic is never dropped
  to make room for the new worker.
- `run --approve-plan`: the plan is shown in full and nothing is edited until you answer
  yes, edit (the planner revises with your note) or no. Before each repair round you may
  add a note for the worker. `--resume` asks again for a plan nobody approved.
- `orchestra logs RUN_ID [--follow] [--json]`: a run's steps and progress, agents' actions
  included; runs started for it (racers, rungs) are tagged.
- `orchestra cancel RUN_ID [--wait S] [--force]`: the run stops its agent itself and
  becomes `cancelled` (the worktree stays for `--resume`). If it does not stop in time,
  its process is killed, but only when its PID and start time still match, and not when
  that process also runs other tasks unless `--force`. Exit 0 when it stopped, 1 when the
  run had already finished or is still running.

- `orchestra clean [--older-than DAYS] [--branches] [--yes]`: lists, and with `--yes`
  removes, the worktrees and `orchestra/*` branches of runs that finished at least DAYS
  (default 7) ago, plus their progress logs. Only worktrees inside ai-orchestra's own folder
  are touched; branches of successful runs (results you may still merge) only with
  `--branches`; running runs never.

### Changed — paid usage is opt-in per vendor (audit G1, G2, G9)
- `[providers.<name>] allow_paid` (default `false`, user file only): while off, a pool whose
  account can overflow into paid credits is blocked (Codex credits, Google AI credits);
  when on, an exhausted pool stays usable and the CLI's own paid overflow takes over.
- `routing.codex_reserve = 0.40` keeps part of Codex for your own ChatGPT work; both
  reserves may only be set in the user config now.
- `[providers.copilot] max_ai_credits`: an optional hard ceiling per Copilot task.

### Changed — a shared Python API for the window and the MCP server (audit A.4)
- `orchestra.application`: `Project` (settings come from the chosen folder), the run
  operations (`run`, `resume`, `estimate_run`, `run_race`, `run_escalation`, `run_batch`),
  each refusing nested calls itself; the CLI calls the same code, its output is unchanged.
- Decisions: the engine awaits a `Decider` (edit, verify, commit, plan gate, repair note)
  with typed requests; `NoOperator` refuses edits, checks and commits unless allowed.
- Monitoring: `snapshot`, `events_since` (pages with a cursor), `recent`, `request_cancel`.
- Typed events with an envelope (`orchestra.events`) for live views.
- `orchestra cancel` never kills a long-lived host (window, MCP server), even with `--force`.

### Added — phase 12: convenience
- Live progress in `ask`, `council` and `run` (see below).
- `--lang ru|en` (or `ORCHESTRA_LANG`) and a "what to do" hint after errors.
- `orchestra history [RUN_ID]`: past runs with status, agents, time, estimated cost of the
  5-hour window and branch.
- `orchestra rules sync`: one rules file for every agent (AGENTS.md is the source, CLAUDE.md
  imports it).
- `--estimate` on `ask`, `council` and `run`: the agents it would call and their likely
  quota cost, calling none.

### Added — phase 11: free and local AI
- Free-plan pools, a per-pool `budget` share of each window, and parking until a reset
  instead of any paid overflow.
- GitHub Copilot CLI provider (read-only roles).
- OpenCode provider: free Zen models by default, OpenRouter `:free` models, local Ollama
  models (cloud and not-downloaded models refused); its own `local` pool.
- `orchestra setup`, the first-run wizard (see below).

### Security — audit of phases 10-13 (`docs/audit/2026-12-phase-a-d.md`)
- Everything the CLI prints passes through one filter: escape sequences, control and bidi
  characters, Unicode tag characters and zero-width characters in agent-written text can
  no longer rewrite, hide or fake what you read. Invisible "ASCII smuggling" characters are
  also stripped from text sent to other agents.
- The controller's own git commands in a worktree no longer follow the `.git` file the
  agent could rewrite (a fake git dir with `core.fsmonitor` ran a command on the host).
- `--resume` verifies (and reviews) again before it commits: it could commit failing code
  as `done` after a stop inside the repair loop.
- A forced cancel on Linux/macOS stops the agents too (SIGTERM is handled like Ctrl+C).

### Fixed — audit of phases 10-13
- Ctrl+C marks this process's runs `cancelled` and exits 130 without a traceback.
- `--resume` claims the run (running again, new owner) and refuses race/escalate parents,
  finished runs and runs another live process still works on.
- An error outside the steps (worktree, a declined `--confirm`, commit) closes the run as
  `failed` instead of leaving it `running`.
- `.orchestra.toml` is read from `--cwd`, the project the agents work in.
- The state database migrates safely when two processes open it at once; `git worktree
  add` retries while another process holds a git lock.
- Antigravity's idle limit defaults to 1200 s: it prints its answer only at the end.
- On Windows, Maven and Gradle are autodetected only when a native `mvn.exe`/`gradle.exe`
  exists (their `.cmd`/`.bat` launchers failed every run).

### Added
- `install.ps1`: one-line Windows installer (`irm .../install.ps1 | iex`) that checks Python
  and git, installs for the current user, puts `orchestra` on the user PATH and lists the
  agent CLIs it finds.
- `orchestra setup`: first-run wizard. Writes the commented config if there is none (never
  overwrites), runs `doctor` without the canary (no quota) and lists, per missing CLI or
  sign-in, the install or subscription login command to run yourself; exit 1 while no
  agent CLI is ready. `install.ps1` runs it when the installed version has it.
- README (EN/RU): "Quick start" replaces "Install", with the PATH fix and `python -m
  orchestra` as a fallback; says plainly that ai-orchestra is a command-line tool.
- Live progress in `ask`, `council` and `run`: each agent's steps (`Read app.py`,
  `run pytest -q`, `edit src/x.py`) are printed to stderr as the CLI reports them, with
  start and finish lines; `--json` stays quiet. Text from the CLIs is stripped of
  terminal escapes and control characters before it is shown.
- `orchestra doctor` says what it is checking before it starts (on stderr, not with
  `--json`): `--deep` runs a short task on every CLI and used to sit silent for minutes.

### Changed — phase 10: flexible foundation
- Providers live in a registry (`providers/registry.py`): a new agent CLI is one
  `Provider` subclass that declares its vendor, aliases, default model and effort,
  overage hint and quota pool. Role parsing, vendor checks, pools, `doctor` and config
  read those attributes instead of hand-written tables.
- `[providers.<name>]` accepts a table for any registered provider; a table no provider
  claims (e.g. a typo such as `[providers.codx]`) is an error instead of being ignored.
- Verification detects more than pytest: `npm`/`pnpm`/`yarn`/`bun` (only for a real
  `scripts.test`, manager from the lockfile), `deno test`, `cargo test`, `go test ./...`,
  `dotnet test`, Maven and Gradle; a polyglot repository gets one check per toolchain.
  Project launchers (`gradlew`, `mvnw`, `node_modules/.bin`) are never run. On Windows an
  `npm.cmd`/`pnpm.cmd`/`yarn.cmd` shim runs as `node.exe` plus the package's entry script;
  other `.cmd`/`.bat` tools stop with a hint to set `[verify] commands`. Toolchain paths
  (`JAVA_HOME`, `CARGO_HOME`, `GOPATH`, …; local paths only, no proxy URLs) reach
  verification commands.

### Security
- Verification commands (agent-written code) get `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`
  without `user:password@`; the proxy host stays. The official CLIs keep the full value.

### Fixed
- `--members codex,manual` (documented for the web-chat relay) no longer fails with
  "unknown provider in role 'manual'". Config still cannot name the relay: `[roles]`
  rejects `manual` like the routing tiers do, so a project file cannot park a run on it.

## [0.2.0] - 2026-12-16

### Added — phase 9b: pinned-worker arms
- Bench arm `orchestra:<role>` pins the orchestrator's worker (e.g. `orchestra:agy`); the
  paired table compares every orchestrator arm with every solo arm.
- Hard-suite pilot result (solo Codex 10/10) in the README; ADR 0010 amendment fixes the new
  hypothesis (`orchestra:antigravity` vs `solo:antigravity`) before it ran.
- Weak-worker result in the README and ADR 0010: 9/10 vs 9/10, 10 ties, p = 1.0, so the
  hypothesis is not supported; the orchestrator cost about 2.5x the time.

### Fixed — phase 9b
- An Antigravity writer whose shell command was denied (always, under `--sandbox` on
  Windows) and that then returned an empty response no longer fails the step; the denial
  is a warning and tests decide. Read-only requests still fail on a denial.

### Added — phase 9: hard suite and paired statistics
- Hard benchmark suite (`--suite hard`, ids `hard/<name>`): ten small projects, five fixes
  and five features, whose README states rules that are easy to miss; reference solutions
  and hidden tests, all passing `--self-check` (ADR 0010).
- Paired comparison of the orchestrator against each solo arm on the same tasks (wins,
  losses, ties, exact two-sided sign test), in `bench` output, `--report` and `--json`.
- `bench --k N` runs every pair N times; results carry a `rep` number and resume by it.

### Changed
- `bench --report --json` returns `{"summary": [...], "paired": [...]}` instead of a list.
- `--suite all` (the default) now includes the hard suite.

## [0.1.0] - 2026-12-15

First public release (pre-alpha). Everything below, phases 1–7, ships in it.

### Changed — phase 8: publication
- README (EN/RU): status set to v0.1.0, install-from-GitHub section. Not on PyPI yet.

### Added — phase 7: benchmark and docs
- `orchestra bench`: orchestrator vs solo agents on the same tasks, judged by hidden
  tests; `--smoke`/`--full`/`--tasks`, `--exhausted` (deficit scenario), resumable JSONL
  results that pause at the first quota error, `--dry-run`, `--report`, `--self-check`.
  Metrics: solve rate with 95% Wilson CI, median/p90 time, patch size, 5-hour-window share
  per solved task (ADR 0009).
- Ten own multi-file tasks with hidden tests and reference solutions; Aider Polyglot
  Python (34) downloaded on first use, pinned.
- README rewritten with a workflow diagram; Russian README; COMPLIANCE.md mapping each
  invariant to the vendors' current terms (read 2026-12-14).

### Security (phase 7)
- The benchmark judge runs hidden tests from a controller-owned folder under `python -I`
  with an empty pytest config: an agent's conftest, pytest.ini, planted `pytest.py` or
  symlinks cannot change the verdict.

### Added — phase 6: plugins and manual relay
- `plugin/`: skills `ask`, `council`, `review`, `run`, `status`, `doctor` for Claude
  Code, Codex and Antigravity, with a local marketplace in `.claude-plugin/`. Installs
  from a local path in all three CLIs (ADR 0008).
- Manual relay (`--provider manual`, `--members codex,manual`): prompt and answer travel
  through files in `<state>/relay/` so a web chat can take part; opt-in, read-only,
  never routed automatically.
- Opt-in live tests: `pytest -m live` (now actually skipped unless selected).

### Security (phase 6)
- `ORCHESTRA_DEPTH`: agents launched by ai-orchestra cannot start nested `ask`,
  `council`, `review`, `run` or `doctor --deep` (no plugin recursion, no double spend).
- A project `.orchestra.toml` cannot configure `providers.manual`.

### Fixed — phase 6
- Naming a disabled provider (`ask --provider X`) now explains how to enable it instead
  of failing with a `KeyError`.
- CI on Windows ignored `ruff check` failures (multi-line `pwsh` steps only fail on their
  last command); each check is now its own step.

### Added — phase 5: verify-first runs
- `orchestra run --mode auto|fix|refactor|test|docs|plan|research` (custom modes in
  `[modes.*]`): isolated git worktree on a fresh `orchestra/<run>-<slug>` branch, one
  worker, tests decide, blind critic from another vendor, up to `max_fixes` repairs,
  commit by the controller only.
- `--dry-run`, `--confirm`, `--resume RUN_ID` (SQLite checkpoints), `--verify`,
  `--max-fixes`, `--critic`; `orchestra modes`.
- Guards found live: a worker that claims success but changes nothing is caught; a
  "failing" reproduction with no tests run is rejected; build junk is never committed.

### Fixed
- Antigravity writers: first shell command was denied in print mode and agy returned an
  empty SUCCESS; writes now run with `--sandbox` + `proceed-in-sandbox`, and
  `denied_actions` surface as a `denied` error.
- Unique branch names when run ids repeat (recreated state database).

### Security (phase 5 review)
- A project `.orchestra.toml` can no longer set `modes` or `verify` (it could have
  redefined `auto` as a non-isolated writing mode or switched off the critic); read-only
  modes cannot contain write steps; the engine refuses writes without a worktree.
- Verification programs are resolved on `PATH` only (never the current/repository
  directory) and refused if they live inside the repository; a git-tracked `.venv`
  interpreter is never executed.
- `--confirm` also asks before running verification on agent-written code; the accepted
  risk is documented in SECURITY.md.

### Added — phase 4: router, cost model, configurability
- Deterministic quota-aware router with explainable rankings (`orchestra route`), pool
  states burn/normal/save/blocked/unknown, Claude reserve, failover to another pool once.
- `ask` is routed by default (`--tier quick|standard|deep`); council members and
  synthesizer, and review critics, default to `auto`.
- Learned cost model: quota deltas measured around each routed run, EWMA per model.
- Configurable roles, tier tables, strategies, thresholds, weights; profiles (built-in
  `cheap`, `fast`, `max-quality`, `night-burn` + user `[profiles.*]`); global
  `--profile` / `--strategy`; per-key provenance.
- Commands: `route`, `models`, `config [--sources]`, `profiles`, `init`; `status` shows
  pool states.

### Fixed
- Cached quota windows past their reset time now count as empty (stale Claude snapshot
  kept the pool blocked).
- Antigravity's sliding 5-hour window: small negative drift is treated as ≈ zero cost.
- A project `.orchestra.toml` can no longer select a profile (`profile = …`): only `--profile`
  or the user file may, so a repository cannot activate a trusted user profile.

### Added — phase 3: council and review
- `orchestra council`: independent answers from several agents (any `provider:model@effort`),
  anonymized synthesis, no debate rounds (ADR 0004).
- `orchestra review`: blind critics from a different vendor than the author read spec,
  diff (`git diff`, `--base`, `--staged`, `--diff-file`) and test log; findings merged by
  location with agreement shown; `--fail-on` exit code for CI.
- Structured output through all three CLIs (`--json-schema` / `--output-schema`), strict
  schemas generated from pydantic models and validated (ADR 0005).
- Prompt hardening: untrusted text fenced in random-boundary data blocks, invisible and
  bidi characters removed.
- Roles `provider[:model][@effort]` with aliases (claude, codex, agy/gemini).

### Added — phase 2: providers and telemetry
- Providers for Claude Code, Codex and Antigravity: subscription check, live model
  catalog, zero-cost quota (Codex app-server, `agy usage --json`; Claude from
  `rate_limit_event`), runs with prompts on stdin, read-only and workspace-write access,
  normalized errors (`quota`, `auth`, `timeout`, `invalid-output`, `policy`, …).
- `ProcessSession`: supervised long-lived child for JSON-RPC (same Job Object guarantees).
- `orchestra doctor [--deep]` (binaries, versions, subscription logins, quota, overflow
  warnings, read-only canary), `orchestra status`, `orchestra ask`.
- Policy: `blocked_models` (Fable on Claude Pro by default), safe-token validation of
  model/effort names; attempts and quota snapshots recorded in the state store.
- Contract fixtures captured from the real CLIs; fake CLIs for end-to-end tests.

### Fixed
- Antigravity read-only: `request-review` did not stop writes in print mode (caught by
  the canary); now enforced with `permissions.deny` rules.
- `blocked_models` is user-config-only, so a repository cannot unblock paid models.
- Claude Code runs never load the repository's `.claude/settings.json` (`--setting-sources
  user`): its hooks would execute shell commands even in read-only mode (negative control
  confirmed the escape). The canary now also checks editing an existing file, shell
  commands and repository hooks.

### Added — phase 1: foundation
- Phase 1 foundation: process transport (native executables only, prompts via stdin,
  Windows Job Object / POSIX session tree kill, wall-clock and idle timeouts, bounded
  output), executable resolver that maps npm shims to native binaries, child-environment
  allowlist that strips API keys and session variables, SQLite state store with
  migrations, layered TOML configuration, `orchestra --version` and `orchestra paths`.
- ADRs 0001–0003, research reports, CI on Windows and Ubuntu.

### Security
- A project `.orchestra.toml` is untrusted: it can no longer set `providers.*.executable`
  or `state_dir` (only the user config can), so a cloned repository cannot make
  ai-orchestra launch an arbitrary program.

[Unreleased]: https://github.com/Sarimxxx/ai-orchestra/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Sarimxxx/ai-orchestra/compare/v0.2.0...v1.0.0
[0.2.0]: https://github.com/Sarimxxx/ai-orchestra/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Sarimxxx/ai-orchestra/releases/tag/v0.1.0
