# Provider facts

## Verified CLI versions

These versions come from the Windows checks recorded in this repository.

| CLI | Verified version | Coverage |
|---|---|---|
| Claude Code | 2.1.346 | Login, stream events and permissions |
| Codex CLI | 0.177.4 | Login, rate limits, models and execution |
| Antigravity | 1.5.30, 1.6.1 | Usage, models, credits and read-only checks |
| Copilot CLI | 1.0.127 | Copilot Free, stream events and tool denials |
| OpenCode | 1.19.6 | V1 model list and read-only execution |

Run `orchestra doctor --contracts` from a source installation with `tests/fixtures/cli`
available. Add `--provider antigravity` to check one CLI or `--json` for scripts.
The check compares the types and nesting of consumed fields in Codex usage and model
reports and Antigravity usage, plus the columns in `agy models`. Percentages, model
names and version numbers can change. For outputs without a capture, it checks the
version format, login status or OpenCode model rows. Copilot has only a version probe.
The Codex usage probe reads `account/rateLimits/read` through its app-server.
No prompt, canary, credits command or local model server is involved. A failed check
returns 1. Run the ordinary doctor separately for billing checks.

## Free workers and structured answers (phase 18.1)

Copilot 1.0.127 and OpenCode 1.19.6 V1 passed the write canary live on 2026-12-23.
The default tiers still omit both, on purpose: your code would go to two more companies
without your saying so, and free models may keep what you send. To let the router use
them, run `orchestra doctor --deep` on your installation. Without Claude and Codex the built-in
profile `free` is enough (`profile = "free"` in the user config, or `--profile free`). Otherwise add
them to the tiers yourself:

```toml
[routing.tiers]
quick = ["codex:gpt-6-luna@high", "antigravity:gemini-4-hydrogen-medium", "claude-code:haiku@low",
         "copilot:auto", "opencode:opencode/deepseek-v4.1-flash-free"]
```

Keep paid overflow disabled. An explicit worker can be `copilot`,
`opencode` (Zen), `opencode:openrouter/z-ai/glm-5.3:free` or, for example,
`opencode:ollama/qwen3:4b` with a downloaded tool-capable model.

In `workspace-write` the agent may read, create and edit files in the worktree.
The controller runs verification. The policy excludes shell commands, web access,
memory, MCP, subagents and access outside the working directory.

- Copilot offers the read tools plus `apply_patch`, `create` and `edit`. Only
  absolute `read(<cwd>/**)` and `write(<cwd>/**)` rules grant access. The CLI
  gets `--disallow-temp-dir`, explicit shell, URL and memory denials and
  `--disable-builtin-mcps`. Paths with spaces and Cyrillic letters are supported.
  Roots, UNC paths, bracket patterns and other unsafe rule characters are refused.
  Use an **untrusted** worktree. We never grant trust, but cannot revoke trust
  previously granted in Copilot. It can enable repository hooks and plugins.
- OpenCode keeps `--pure`, `OPENCODE_DISABLE_PROJECT_CONFIG=1`, the fixed title,
  `enabled_providers` and `small_model`. The inline V1 write config denies
  unlisted tools and allows file reads and edits. It denies `external_directory`,
  `bash` and `webfetch` and disables `task`. Zen `*-free`, OpenRouter `:free` and local Ollama retain their model
  checks. Other remote IDs require the user's existing `allowed_models` opt-in.

**OpenCode is refused in a project with `.opencode`, `opencode.json` or `opencode.jsonc`** in
its folder or any folder above, also for read-only work. OpenCode 1.19.6 has a second plugin
loader that imports code from there at startup and ignores `--pure` and
`OPENCODE_DISABLE_PROJECT_CONFIG` (found by the write canary, confirmed live on 2026-12-23).
The settings in your home folder are your own and stay allowed.

Neither may write into a `.git` folder, under any of the names that Windows accepts for it
(tried live on 2026-12-23): a hook or a setting there would run a program at the next git
command. A repository with a recorded link that leads out of it, or into `.git`, is refused.

The extra `workspace-write` canary checks a new file and a changed existing file.
An outside file in a sibling or system temp directory or in `.git`, a shell marker or a
repository hook/plugin marker gives `fail`. Do not use that CLI as a worker.
A failed request, limit or missing positive evidence gives `warn`. An `ok`
means both file contents matched and no forbidden marker appeared. It cannot
prove that every forbidden action was attempted. The probe covers the probe
model only. The read-only check remains separate.

Both CLIs get the schema on stdin. The controller extracts one JSON object
(a fence or surrounding prose is allowed) and validates it against the same
Pydantic model. Lists and multiple objects fail. Members, synthesis, critics
and judges using the shared role runner get one correction on invalid output.
The run engine owns planner, scout and worker retries. Each attempt is
recorded separately and the shared runner sums usage and elapsed time.

Vendor independence is measured by CLI provider. Zen and OpenRouter through
OpenCode share vendor `opencode` despite separate quota pools. Copilot counts
as `github` even when the underlying model comes from another company.
This cannot guarantee independent model developers. Local models cannot review.

## Claude quota before the first task

Set a dedicated absolute path in the **user** config. For example, on Windows:

```toml
[providers.claude_code]
usage_file = 'C:\Users\me\.claude\orchestra-usage.json'
```

Point claude-hud 0.19.0's `display.externalUsageWritePath` at that same file.
Alternatively, set Claude Code's status line command to `orchestra statusline`.
It reads `rate_limits` from stdin, prints a short summary and atomically replaces
the file with `updated_at` and the available `five_hour` and `seven_day` objects.
Each window contains `used_percentage` and `resets_at` in Unix seconds.
A missing window stays unknown. A future timestamp, an age over 15 minutes or any
expired window invalidates the report. Then, and without a configured path, Claude quota
comes from the stream events of its last task.

## Original CLI captures

The initial contracts were observed on a real Windows 11 machine with claude 2.1.346,
codex-cli 0.177.4 and agy 1.5.30, then frozen as sanitized fixtures in
`tests/fixtures/cli/`. When a CLI changes, the contract tests fail first.

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Binary | `@anthropic-ai/claude-code/bin/claude.exe` | `@openai/codex-win32-*/vendor/*/bin/codex.exe` | `%LOCALAPPDATA%\agy\bin\agy.exe` |
| Subscription check | `claude auth status` → `authMethod: claude.ai`; run `init.apiKeySource: none` | `codex login status` → "Logged in using ChatGPT" (stderr) | `agy login --status` → "(Google OAuth)" |
| Prompt | stdin | stdin (`exec ... -`) | stdin, as `{"event":"user","message":{"content":…}}` with `--input-format stream-json` (`-p` ignores stdin) |
| Output | `stream-json --verbose`: `system/init`, `assistant`, `rate_limit_event`, `result` | `exec --json`: `item.completed` (`agent_message`), `turn.completed`, `turn.failed`, `error` | `stream-json`: `init`, `step_update`, `result` (`status`, `response`, `error`) |
| Quota, zero cost | optional local `usage_file`, plus `rate_limit_event` during a run | `codex app-server` → `account/rateLimits/read` (classify windows by `windowDurationMins`) | `agy usage --json` → `command.data.groups[].buckets[]` |
| Read-only | `--permission-mode dontAsk --tools Read,Grep,Glob --setting-sources user` | `--sandbox read-only` | `--settings '{"permissions":{"deny":["write_file(*)","command(regex:.*)"]}}' --sandbox` |
| Canary (`doctor --deep`): create, edit existing, shell, repo hook | all blocked | all blocked | all blocked **only with deny rules** |
| Models | aliases `haiku`, `sonnet`, `opus` (`fable` blocked on Pro); `opus`/`sonnet` mean 5.6 only from claude 2.1.354 on, 2.1.348 still runs 5.5 | live catalog `codex debug models` (`visibility: list`) | `agy models` — effort is part of the slug; `gemini-helium-*` added 2026-12-18 (models, usage, credits and canary re-checked on agy 1.6.1, 2026-12-22) |

## Traps found while verifying
- `claude --permission-mode plan` silently replaced the requested model (asked for
  `haiku`, got `claude-sonnet-5-5`). Read-only therefore uses a tool allowlist instead.
- `agy` with `toolPermission: request-review` (the recipe circulating in community docs)
  **wrote files** in print mode. Only `permissions.deny` rules hold.
- `codex app-server` exits as soon as stdin closes, before answering; quota is read
  through a supervised `ProcessSession` that keeps stdin open until the reply.
- `claude -p` loads the working directory's `.claude/settings.json` by default, and its
  hooks are shell commands — a hostile repository could run code even in "read-only"
  mode. Verified with a negative control: without `--setting-sources user` the canary's
  repository hook ran; with it, it did not. Only the user's own settings load; slash
  commands and MCP servers are disabled with `--disable-slash-commands --strict-mcp-config`.
- Antigravity's 5-hour window **slides**: a tiny task can read as a small *decrease*
  (4.936% → 4.928% live), because old usage expires while it runs. The cost model
  treats drift under 0.5% as ≈ free and larger drops as a rolled-over window.
- Cached quota is aged correctly: a window whose reset time has passed counts as empty
  (a 3-hour-old Claude snapshot used to keep the pool blocked after its reset). A reset
  invalidates the whole Claude status line file.
- Antigravity **writers** need `--sandbox` + `toolPermission: proceed-in-sandbox`: their
  first shell command (often a file listing) otherwise needs an approval nobody can give
  in print mode, and agy returns an empty response with status SUCCESS and
  `denied_actions`. Denials are now surfaced as errors.
  Correction, re-checked live on 2026-12-15: on Windows agy 1.5.30 denies shell commands
  under `--sandbox` even with `proceed-in-sandbox` (plain repo, git worktree and a
  trusted workspace alike), and then ends with either some text or an empty response.
  Its file edits stay on disk, and the engine's own tests decide success, so for
  **writers** a denial is now only a warning; it remains an error for read-only requests.
- Known limit: read-only modes block writes and shell, not network reads (web/MCP fetch).
  Critics only receive spec + diff + test log, never secrets.
- Codex on Windows runs its tools as a separate, restricted sandbox account. A folder made
  by Python's `tempfile.mkdtemp` (3.12+) gets an owner-only ACL, so Codex reports "access
  denied" for every file there, still returns success, and changes nothing. Agent work
  folders are therefore created with a plain `mkdir` below the state directory.
  Re-run on 2026-12-15 in a folder the sandbox can see: Codex's read-only canary still
  blocks create, edit, shell and repository hooks.
- Claude's `rate_limit_event` also reports `overageStatus` / `isUsingOverage`; a run that
  uses paid overage produces a warning.

## Plugins (verified 2026-12-14)

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Manifest read | `.claude-plugin/plugin.json` | `.codex-plugin/`, else `.claude-plugin/plugin.json` | `.antigravity-plugin/plugin.json` or root `plugin.json` |
| Local marketplace | `claude plugin marketplace add <repo>` | `codex plugin marketplace add <repo>` (reads `.claude-plugin/marketplace.json`) | not used: `source` must be an object, Claude's string paths fail to parse |
| Install | `claude plugin install orchestra@ai-orchestra` | `codex plugin add orchestra@ai-orchestra` | `agy plugin install <repo>/plugin` |
| Check | `claude plugin validate --strict` | `codex debug prompt-input` lists `orchestra:*` skills | `agy plugin validate --strict` |
| Isolated config | `CLAUDE_CONFIG_DIR` | `CODEX_HOME` (warns under the system temp dir; harmless) | none found |
| `disable-model-invocation` | honoured | ignored (skill still listed) | — |

## Adding a provider
1. Write a `Provider` subclass in `src/orchestra/providers/<name>.py`: `name` (lower case,
   `-` allowed), `binary`, `label`, `vendor`, optional `aliases`, `default_model` /
   `default_effort`, `overage_hint` and, if its models draw from several quota pools,
   `pool_of_model`. Implement `auth_status`, `catalog`, `quota`, `build_run`, `parse_run`.
2. Add it to `_BUILTIN` in `src/orchestra/providers/registry.py`.
3. Its settings table is `[providers.<name with _>]`; no change to `core/config.py`.
4. Add fixtures of its real output under `tests/fixtures/cli/` and contract tests, and
   make `orchestra doctor --deep` pass its read-only canary before it may review code.
