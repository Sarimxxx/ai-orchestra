# Provider facts (verified 2026-12-13)

Everything below was observed on a real Windows 11 machine with claude 2.1.346,
codex-cli 0.177.4 and agy 1.5.30, then frozen as sanitized fixtures in
`tests/fixtures/cli/`. When a CLI changes, the contract tests fail first.

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Binary | `@anthropic-ai/claude-code/bin/claude.exe` | `@openai/codex-win32-*/vendor/*/bin/codex.exe` | `%LOCALAPPDATA%\agy\bin\agy.exe` |
| Subscription check | `claude auth status` → `authMethod: claude.ai`; run `init.apiKeySource: none` | `codex login status` → "Logged in using ChatGPT" (stderr) | `agy login --status` → "(Google OAuth)" |
| Prompt | stdin | stdin (`exec ... -`) | stdin, as `{"event":"user","message":{"content":…}}` with `--input-format stream-json` (`-p` ignores stdin) |
| Output | `stream-json --verbose`: `system/init`, `assistant`, `rate_limit_event`, `result` | `exec --json`: `item.completed` (`agent_message`), `turn.completed`, `turn.failed`, `error` | `stream-json`: `init`, `step_update`, `result` (`status`, `response`, `error`) |
| Quota, zero cost | — (only `rate_limit_event` during a run) | `codex app-server` → `account/rateLimits/read` (classify windows by `windowDurationMins`) | `agy usage --json` → `command.data.groups[].buckets[]` |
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
  (a 3-hour-old Claude snapshot used to keep the pool blocked after its reset).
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
