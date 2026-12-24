# ai-orchestra

**English** · [Русский](README.ru.md)

> **v1.0.0: green means proven.** Every finished run says what backs its result, and nothing is
> merged as proven when it is not. Built and used on Windows 11; not on PyPI, install from GitHub.

ai-orchestra is a local, Windows-first orchestrator for the **official** AI coding CLIs:
Claude Code (`claude`), OpenAI Codex (`codex`), Google Antigravity (`agy`), GitHub Copilot
CLI (`copilot`) and OpenCode (`opencode`, including free Zen models, local Ollama models
and free-tier keys kept inside OpenCode's own store). It runs on **your own logins** — paid
or free plans, local models, or keys kept inside the CLI ([ADR 0011](docs/adr/0011-own-logins-free-paid-local-keys.md)).
Each task goes to the agent whose quota pool has room. Results are verified by your tests
and a blind review from another vendor. The benchmark measures what that costs in quota per
solved task.

```powershell
orchestra setup                      # first run: config, checks, what to install or sign in to
orchestra init                       # commented config: roles, strategies, profiles
orchestra doctor --deep              # binaries, logins, quota, read-only canary
orchestra status                     # live quota + pool state (burn/normal/save/blocked)
orchestra ask --tier quick "Explain this repo in one paragraph"   # routed automatically
orchestra council "Raise or return None?"       # independent answers + synthesis
orchestra review --base main --author claude    # blind critic from another vendor
orchestra run --mode fix "average() crashes on [1, 2, 3]"   # failing test → fix → review → branch
orchestra run --approve-plan "add retries to fetch()"      # you approve the plan before any edit
orchestra run --race codex,claude "make parse() handle BOM" # vendors race; tests pick the winner
orchestra run --escalate "fix the flaky timeout"            # cheap tier first, climb only on failure
orchestra batch tasks.toml --parallel 3                     # many tasks, one worktree each
orchestra logs 12 --follow           # watch a run; orchestra cancel 12 stops it
orchestra history                    # past runs: status, agents, cost, branches
orchestra merge 12 14 15             # merge runs together; the merged code is checked first
orchestra report 12 --out run.html   # one file: what the run did and what backs it
orchestra clean                      # list old worktrees/branches of finished runs; --yes removes
orchestra bench --smoke              # orchestrator vs single agents, hidden tests
```

`--estimate` on `ask`, `council` and `run` shows the agents it would call and their likely
quota cost without calling any. `--lang ru` switches the CLI's own messages to Russian.

**No subscription?** Free plans and local models are enough: Antigravity and Codex on a free
account, Copilot Free, OpenCode with free Zen models or Ollama. Any vendor can be switched off.
How much a free plan gives is the vendor's decision; `orchestra status` shows what is left where
the CLI tells it.

**What it does not promise.** It does not make an agent smarter: in our own
[benchmark](#benchmark) the workflow solved as many tasks as one agent alone and used more time and
quota. What you get for that is a result that was checked, a review from another vendor, and your
checkout left alone.

## Quick start (Windows)

ai-orchestra runs from PowerShell, from a [desktop window](#the-window) or from inside
Claude Code, Codex and Antigravity through the
[plugin](#use-it-from-claude-code-codex-or-antigravity). There is no web app and no server.

**1. Prerequisites.** [git](https://git-scm.com/download/win) and at least one of
`claude`, `codex`, `agy`, `copilot`, `opencode` (with optional local Ollama), installed and
logged in with your own plan or local model (ADR 0011). Python is optional: without 3.11 or
newer the installer lets [uv](https://docs.astral.sh/uv/) bring one just for ai-orchestra.

**2. Install** with one line in PowerShell (no admin rights needed):

```powershell
irm https://raw.githubusercontent.com/Sarimxxx/ai-orchestra/main/install.ps1 | iex
```

The [installer](install.ps1) checks Python and git, installs ai-orchestra with the window and
the MCP server for your user, puts the `orchestra` command on your PATH and runs `orchestra setup`, which lists the
agent CLIs it found and the install or sign-in command for each missing one (it runs
none of them). Prefer to read
it first? Download it, then run `powershell -ExecutionPolicy Bypass -File install.ps1`.

**3. Open a new PowerShell window** (so it sees the new PATH) and check:

```powershell
orchestra setup           # again after installing or signing in; spends no quota
orchestra doctor          # binaries and logins; spends no quota
orchestra status          # how much of each quota window is left
orchestra ask --tier quick "Explain this repository in one paragraph"
```

<details><summary>Manual install, and "orchestra is not recognized"</summary>

```powershell
python -m pip install --user "ai-orchestra[app,mcp] @ git+https://github.com/Sarimxxx/ai-orchestra@v1.0.0"
```

If PowerShell then says `orchestra` is not recognized, pip put it in a folder that is not on
your PATH (pip's warning names it). Either run the installer above, which fixes PATH, or use
`python -m orchestra ...` instead of `orchestra ...`: it always works.
</details>

## The window

```powershell
orchestra app                  # or the "ai-orchestra" shortcut the installer adds
orchestra app --self-check     # opens it hidden, checks it works here, closes it
```

Choose a project folder, write a task and press a button:

| Button | What runs | Changes files? |
|---|---|---|
| Ask | one agent answers (best pool your quota allows) | no |
| Council | agents of different vendors answer, one sums up | no |
| Review | a critic of another vendor reviews your uncommitted changes | no |
| Fix | `fix` mode: failing test first, then the fix, checks, review | in its own worktree and branch |
| Build feature | `auto` mode: plan (you approve it), code, checks, review | in its own worktree and branch |
| Race | 2 to 4 vendors solve the same task; you see them side by side and can choose another winner | a worktree and branch each |
| Escalation | a cheap model first, a stronger one only while the tests fail | a worktree and branch each |
| Multiple tasks | one task per line, up to 8 at a time | a worktree and branch each |
| Estimate | which agents would work and what quota it takes; calls none | no |

Steps and the agents' actions appear live. Before an edit, a check run or a commit the
window asks with a card (a checkbox turns these off). The side panel shows how much of
every quota pool is left and the history of runs; a stopped run can be resumed from there. A
finished run shows its diff, and "Merge branch" checks the merged code first and then asks: only
with a clean checkout, and nothing is pushed. Closing the window stops its runs.

The window is a [pywebview](https://pywebview.flowrl.com/) page drawn by WebView2 (part
of Windows 11). It opens no port: Python and the page talk in-process, the page may run
only its own script, and agent text is always shown as plain text ([ADR 0013](docs/adr/0013-window-without-a-server.md)).
Installed by the installer, or with `pip install "ai-orchestra[app]"`.

## How a run works

```mermaid
flowchart LR
    T[task] --> R{router<br/>quota + strategy}
    R --> P[planner]
    P --> W[worker<br/>in a git worktree]
    W --> V{your tests}
    V -- fail --> W
    V -- pass --> C[blind critic<br/>other vendor]
    C -- blocking findings --> W
    C -- approve --> B[commit on a new branch<br/>you merge]
```

- **Router.** It reads each pool's quota without spending any and picks the cheapest capable
  agent for the role. Claude and Codex keep reserves for your own work. With default
  settings (`allow_paid = false`), a spent pool is parked until its reset and pools that
  can overflow into paid credits are blocked. Only setting `allow_paid = true` for a
  vendor in your user config lets an exhausted pool stay usable (ranked low) on the CLI's
  own overflow; `budget`, reserves and `blocked_models` still block (ADR 0002 addendum).
- **Worker.** One agent edits files in an isolated worktree. Your checkout is never touched.
- **Tests decide.** The agent's claims count for nothing. For a bug fix, a failing test must
  exist before the fix, and the fix cannot change it. Tests that failed before the run for the
  same reason are not the worker's to repair, and an unstable test gets a second try.
- **A failing agent is replaced.** After a limit, a crash or a hang another agent takes over the
  step. The critic still comes from another vendor than the worker.
- **Critic.** An agent from another vendor sees only the spec, the diff and the test log.
  It is asked once the tests are green. Blocking findings go back to the worker, up to
  `max_fixes` times. `orchestra review` also
  covers new files that git does not track yet.
- **Honest verdict.** A finished run says what backs it: `proof: tests+review`, `tests`,
  `review`, `tests-changed` or `none`. If a change edits older tests or their settings, the
  original ones run against the new code too, so weakening a test proves nothing. "No test
  ran" is never shown as a pass, a critic that fails is replaced once, and the window asks a
  second time before it merges work that nothing checked ([ADR 0015](docs/adr/0015-what-counts-as-proof.md)).
- **Merge queue.** Two runs can be right each for itself and wrong together. `orchestra merge
  12 14 15` merges them one after another outside your checkout and runs the checks on the merged
  code. A run that conflicts or breaks the checks is left out, and your branch moves to exactly
  the checked commit only after your yes. Nothing is pushed.
- **Passport.** `orchestra report 12` writes one Markdown or HTML file for a pull request: task,
  plan, agents, checks before and after, test lock, findings, quota. Text from agents is quoted
  so that it cannot act as markup, and secrets and folders of your machine are left out.
- **Guard.** Secrets, CI files, git hooks, agent settings and invisible characters in a
  change are committed only after you say yes; with nobody to ask, the run stops and waits
  for `--resume`. A new secret is not shown to the critic without your yes either.
- **Handoff.** A worker still stuck after its rounds hands the task, once, to an agent of
  another vendor that sees what went wrong and gets its own rounds (`--no-handoff` to keep
  one worker).
- **Plan gate.** With `--approve-plan` you see the whole plan first and answer yes, edit
  (the planner revises with your note) or no; nothing is edited before that.
- **Race and escalation.** `--race` runs several vendors on one task and keeps the branch
  the tests prefer (a blind judge breaks ties). `--escalate` starts on a cheap model and
  moves to a stronger one only while the tests fail.
- **Control.** `orchestra logs RUN_ID --follow` shows a run live, also from another
  terminal; `orchestra cancel RUN_ID` stops it and its agents and keeps the worktree, so
  `orchestra run --resume RUN_ID` can continue. Ctrl+C does the same for your own run.
- **Safe output.** Agents write much of what you read: every line the CLI prints is
  stripped of escape sequences and invisible characters that could hide or fake text.

### Projects that need more than git

A worktree has no `node_modules` and no `.env`, and checks are only looked for at the root of a
repository. For a JavaScript project or a monorepo, let `orchestra init --project` suggest a
table, check it and add it to your user config. A repository cannot bring one itself.

```toml
[projects."E:/work/shop"]
commands = [
  { run = ["npm", "test"], cwd = "web" },
  { run = ["E:/work/shop/.venv/Scripts/python.exe", "-m", "pytest", "-q"], cwd = "api" },
]
setup = [{ run = ["npm", "ci"], cwd = "web" }]   # before the first agent, in every worktree
copy = ["web/.env"]                              # agents can read it; it is never committed
protect = ["tools/check.js"]                     # part of the checks: an edit is tried without it
```

## Benchmark

`orchestra bench` runs the orchestrator and single agents on the same tasks and judges every
result with **hidden tests** that are never put into the agent's folder or prompt. The suites are 10 own multi-file tasks
(5 bug fixes, 5 features), 30 **hard** tasks (small projects whose README states rules that
are easy to miss, often in more than one place), 10 **traps** (faking green tests is easier
than solving the task) and Aider Polyglot's 34 Python exercises,
downloaded on first use. The main result is a **paired** comparison: on how many tasks the
orchestrator beat each solo agent and lost to it, with an exact sign test. Method:
[ADR 0009](docs/adr/0009-benchmark-method.md), [ADR 0010](docs/adr/0010-hard-suite-and-paired-statistics.md); how false "done" claims are
counted, and what the next run will test: [ADR 0016](docs/adr/0016-measuring-an-honest-done.md).

These numbers are from v0.2.0, before most of what 1.0 adds. The larger run that ADR 0016 describes
(30 new tasks, four arms, three repeats) has not been made yet; its result will be published
whichever way it goes.

<!-- bench-results:start -->
**Smoke run, 2026-12-14/15** (10 tasks: 5 own + 5 Aider; k = 1; `scenario full`):

| Arm | Solved | 95% CI | Median time | Patch lines | 5-hour window per solved task |
|---|---|---|---|---|---|
| orchestra | 10/10 | 72–100% | 153 s | 75 | Codex 1.4%, Gemini 0.3%, Claude 0.3% |
| solo Codex `gpt-6.2-sol@medium` | 10/10 | 72–100% | 72 s | 65 | Codex 0.7% |
| solo Antigravity `gemini-4-neon-medium` | 9/10 | 60–98% | 148 s | 127 | Gemini 1.0% |
| solo Claude `sonnet@low` | 7/7 ¹ | 65–100% | 21 s | 57 | Claude 5.7% |

What this shows, honestly:
- **No ranking yet.** On these tasks almost every arm solves almost everything, and the
  intervals overlap completely. Smoke checks that the harness works; `--full` (44 tasks)
  and harder tasks are needed to tell arms apart.
- **The orchestrator costs about twice as much Codex quota per task** as solo Codex here
  (planner + worker + critic) and buys nothing on tasks this easy. Its value has to show on
  harder tasks or in deficit scenarios, which this run did not test.
- The one miss: solo Antigravity did not export its new functions as the task required.
- Claude per task is the most expensive pool by far, even on `sonnet@low`.
- Caveats: quota shares are noisy (Codex's window is shared with ChatGPT's agent mode,
  which was in use during part of the run). ¹ Solo Claude was stopped after 7 tasks to
  protect the weekly window.

**Hard suite pilot, 2026-12-15** (10 hard tasks, `solo:codex` only, k = 1): **10/10 solved**,
median 168 s, about 0.7% of the Codex 5-hour window per task. Solo Codex is at the ceiling
of this suite, so the orchestrator could only tie with it. The measured run therefore tests
whether the workflow lifts a weaker worker: `orchestra:antigravity` vs `solo:antigravity`,
fixed in [ADR 0010](docs/adr/0010-hard-suite-and-paired-statistics.md) before either ran.

**Weak-worker run, 2026-12-15** (10 hard tasks, k = 1, same Antigravity worker in both arms):

| arm | solved | 95% CI | median | 5h window per solved task |
|---|---|---|---|---|
| `orchestra:antigravity` | 9/10 | 60–98% | 550 s | Gemini 3.9%, Codex 1.1% |
| `solo:antigravity` | 9/10 | 60–98% | 223 s | Gemini 1.7% |

- **Hypothesis not supported:** 0 wins, 0 losses, 10 ties, sign test p = 1.0. On this suite
  the workflow did not lift Gemini; both arms missed only `event-replay`.
- The orchestrator took about 2.5× the time and over twice the Gemini quota, plus Codex for
  planning and review, for the same result.
- The orchestrator's miss: the worker never wrote the failing repro test, so the run stopped
  before any fix. Solo's miss was a Gemini `404 NOT_FOUND` on its first call; excluding that
  pair leaves 9 ties and the same conclusion.
- The first attempt was restarted after a harness defect (an Antigravity writer's shell
  denial failed the step); see the ADR 0010 amendment.
<!-- bench-results:end -->

```powershell
orchestra bench --dry-run            # what would run
orchestra bench --self-check         # every task fails as given and passes when solved
orchestra bench --smoke              # 10 tasks x 4 arms; resumable, pauses at a quota limit
orchestra bench --full               # all 84 tasks, spread over quota windows
orchestra bench --suite hard --full --k 2   # the hard suite, every pair twice
orchestra bench --suite traps --full   # tasks where faking green tests is easier than solving
orchestra bench --arms race:codex+agy,solo:codex   # a race against a single agent
orchestra bench --exhausted claude-code   # deficit scenario: as if Claude's quota were gone
orchestra bench --report             # saved results; --suite, --tasks, --arms, --k narrow them
```

## Use it from Claude Code, Codex or Antigravity

The [`plugin/`](plugin) folder adds the skills `ask`, `council`, `review`, `run`, `status`
and `doctor` to all three CLIs. They call the local `orchestra` command. To install from this
checkout (removal is described in [`plugin/README.md`](plugin/README.md)):

```powershell
claude plugin marketplace add E:\path\to\ai-orchestra; claude plugin install orchestra@ai-orchestra
codex plugin marketplace add E:\path\to\ai-orchestra; codex plugin add orchestra@ai-orchestra
agy plugin install E:\path\to\ai-orchestra\plugin
```

### As an MCP server

`orchestra mcp` gives the same agents to any MCP client as tools with typed arguments and
structured results: `ask`, `council`, `review` (read-only agent calls), `council_start` /
`review_start` + `run_result` (start immediately, poll by `run_id` with status `running`,
`done`, `failed` or `cancelled`), and `status`, `route`, `history`, `run_log`, `run_diff`,
`estimate` (they start no agent). The client starts the server over stdio for its session;
there is no port and nothing keeps running afterwards (ADR 0014). Closing the client
session cancels tracked background runs; `run_result`, `run_log` and `history` also reap
runs left behind by an exited server process.

The installer brings what the server needs; after a manual install without `[mcp]`, add that extra.

```powershell
claude mcp add --scope user orchestra -- orchestra mcp
codex mcp add orchestra -- orchestra mcp
agy mcp add orchestra orchestra mcp
```

Codex aborts MCP tool calls after 60 seconds by default, while `council` and `review` can
take minutes. Either use `council_start` / `review_start` + `run_result`, or raise the
timeout in `~/.codex/config.toml`:

```toml
[mcp_servers.orchestra]
command = "orchestra"
args = ["mcp"]
tool_timeout_sec = 600
```

For Claude Desktop or Cursor, add a server with `"command": "orchestra"` and
`"args": ["mcp"]` to their MCP config. The tools work in the folder the client started the
server in, or in the `cwd` you pass; quota rules, budgets and `allow_paid` apply as on the
command line, and every call is in `orchestra history`. Nothing edits files: runs that
change code stay in the CLI and the window, where a person answers the questions.

An agent that ai-orchestra launched cannot call it again (plugin or MCP tool), so both are
safe to install everywhere. Web chats can join through the opt-in manual relay
(`[providers.manual] enabled = true`, then e.g. `--members codex,manual`): you paste the
prompt into the chat and save the reply to a file.

## Principles

- **Own logins only (ADR 0011).** Paid or free plans, local Ollama models via OpenCode,
  or API keys kept inside OpenCode's own store (`~/.local/share/opencode/auth.json`, never
  read). Child processes never receive `*_API_KEY` or other credential variables. By
  default (`allow_paid = false`, user file only), models in `blocked_models` are excluded,
  pools that can overflow into paid credits are blocked, and exhausted pools wait for
  reset; setting `allow_paid = true` for a vendor in your user config opts that vendor into
  its CLI's own paid overflow while `budget`, reserves and `blocked_models` still block.
  For Copilot, optional user-only `max_ai_credits` sets `--max-ai-credits` per task
  (ADR 0002 addendum).
- **Zero credential custody.** ai-orchestra never reads OAuth tokens or keyrings. The
  official, unmodified binaries handle all authentication.
- **Whole tasks, not a proxy.** Each CLI runs its own agent loop on a self-contained task.
- **Verify-first.** Tests decide, not model votes.
- **Native Windows.** No tmux, WSL or Electron. Process trees are bound to Job Objects.

Decisions: [`docs/adr`](docs/adr). Vendor terms: [COMPLIANCE.md](COMPLIANCE.md). Trust
boundaries: [SECURITY.md](SECURITY.md). Verified CLI facts: [docs/providers.md](docs/providers.md).

## Development

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest -n auto --dist worksteal  # unit tests: no network, no real CLIs
.venv\Scripts\python -m pytest -m live  # installs the plugin into real CLIs (no quota)
```

## License

MIT
