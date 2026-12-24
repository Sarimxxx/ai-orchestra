# Phase B fact check (2026-12-16)

Re-check of third-party CLI facts before phase 11 (free AIs). **Verified** = observed on
this Windows 11 machine. **Docs** = official vendor page read on 2026-12-16 (may change).
**Lead** = third-party blogs only; do not build on it without a live check.

## Installed versions

| CLI | Installed | Latest on npm | Note |
|---|---|---|---|
| claude | 2.1.346 → **2.1.348** | 2.1.348 | updated 2026-12-16 |
| codex | 0.177.4 → **0.178.0** | 0.178.0 | updated 2026-12-16 |
| agy | 1.5.32 | — | self-updated from 1.5.30 |
| ollama | 0.40.22 | — | RTX 4050 Laptop, 6 GB VRAM, driver 621.47 |
| copilot | 1.0.127 (installed in B.2) | `@github/copilot` 1.0.127 | |
| opencode | 1.19.6 (installed in B.3) | `opencode-ai` 1.19.6 | |

After the update, `orchestra doctor --deep` passed on claude 2.1.348, codex 0.178.0 and
agy 1.5.32: binaries, logins and quota read; the read-only canary blocked create, edit,
shell and repo hooks on all three. npm skipped claude's `postinstall` (allowScripts
warning), but the package already ships `bin/claude.exe`, so nothing broke.

## Codex (step B.1)
- **Verified:** `codex app-server generate-json-schema` → `PlanType` enum is `free, go, plus,
  pro, prolite, promax, team, self_serve_business_prolite, self_serve_business_usage_based,
  business, ent26, hc_consumption, law, finserv, enterprise_cbp_automation,
  enterprise_cbp_usage_based, enterprise, edu, edu_plus, edu_pro, sci, sci_plus, unknown`.
  `plan_kind()` maps only `free` to free; `go` is a paid plan, so that is correct.
  `unknown` currently counts as paid (safe direction).
- **Verified:** `RateLimitSnapshot` has `credits {balance, hasCredits, unlimited}`,
  `spendControlReached`, `rateLimitReachedType`; account response has
  `ordinaryUsageAllowed`, `rateLimitResetCredits`. We already warn on credits.
- **Docs** (help.openai.com 11369540): "Codex is included across ChatGPT plans, including
  Free and Go" and lists the CLI as a client; Codex Cloud is not included with Free/Go.
  The pricing page (learn.chatgpt.com/docs/pricing) only names the desktop app for
  Free/Go. Free/Go limits are **not published**; credits are offered to Plus/Pro/Business,
  not stated for Free/Go.
- **Decision (2026-12-16, owner):** no live test on a free account (invariant 5). The
  free path of Codex and Antigravity is covered by fixtures only: synthetic
  `planType: free` / `go` responses built from the verified schema above, marked as
  synthetic in the fixture name. A live free-plan run stays an open item for phase H.

## Antigravity (step B.1)
- **Verified:** `agy usage --json` has no plan/tier field (groups `Gemini Models` and
  `Claude and GPT models`, buckets `weekly` + `5h`, `remaining_fraction`, `reset_time`).
- **Verified:** `agy -p "/credits" --output-format json` is a zero-cost report:
  `command.data.remaining_credits` (0 here) and `upgrade_uri`. Use it as the paid-overflow
  signal (credits > 0 → warn), like Codex `credits`.
- **Trap (verified):** from Git Bash, `"/credits"` is rewritten by MSYS into a path and
  agy answers with a **model call** (~27k tokens spent). Our `run_process` launches the
  native exe, so the orchestrator is not affected; manual checks: PowerShell or
  `MSYS_NO_PATHCONV=1`.
- **Lead:** free Individual tier includes `agy`, quota weekly only, numbers unpublished;
  at the limit a run fails with "Individual quota reached" (exit code 3 reported).
  Re-check the message and exit code live before matching on them.

## GitHub Copilot CLI (step B.2)
- **Docs** (github.com/features/copilot/plans): Free includes CLI and programmatic mode;
  billing is GitHub AI Credits since 2026-06-01 (1 credit = $0.01); Free gets
  "Limited chat and agent usage" (no number) and **cannot buy extra credits**. Paid plans
  can set a dollar budget for overflow → `overage_hint` must say "keep the budget at $0".
- **Docs** (cli-programmatic-reference): `-p PROMPT` takes the prompt in argv; piped stdin
  is also supported, but "ignored if you also provide a prompt with `-p`". Our stdin rule →
  pipe the prompt **without** `-p`; check live that this exits after one turn.
- **Docs:** `--output-format json` = JSONL, but the event schema for prompt mode is **not
  documented** → capture fixtures locally after install.
- **Docs:** read-only via `--available-tools` / `--deny-tool` (kinds: `shell`, `write`,
  `read`, `url`, `memory`, MCP server names); deny beats allow even with `--allow-all`.
  Repo hooks, workspace MCP and repo plugins load in `-p` only with `--trust-folder`.
  Config home: `COPILOT_HOME` (default `~/.copilot`).
- **Docs:** login is `copilot login` (OAuth); token in the system credential store, else a
  plain file under `~/.copilot/`. Env tokens `COPILOT_GITHUB_TOKEN`, `GH_TOKEN`,
  `GITHUB_TOKEN` are already stripped by `core/env.py` (`TOKEN` pattern) — keep it so.
- **Not found:** auth-status command, quota readout in the CLI. `doctor` may have to
  report quota as unknown.

### Verified live (2026-12-16, `copilot` 1.0.127, Copilot Free)
- **Install:** `npm i -g @github/copilot` (no install scripts) puts the native exe at
  `node_modules/@github/copilot/node_modules/@github/copilot-win32-x64/copilot.exe`;
  `copilot` on PATH is only an npm `.ps1`/`.cmd` shim. At run time the exe also unpacks
  into `%LOCALAPPDATA%\copilot\pkg\win32-x64\<version>\`.
- **Plan gate:** before Copilot Free was activated on github.com/settings/copilot, a
  logged-in run printed `Error: Access denied by policy settings` to stderr, exit 1,
  `premiumRequests: 0` (fixture `copilot_policy_denied.*`).
- **Stdin without `-p` works:** the prompt piped on stdin runs one non-interactive turn
  and exits (exit 0, ~9 s). `--output-format json` writes JSONL: `session.start`, …,
  `assistant.message_delta`, `assistant.message` (`content`, `toolRequests`),
  `tool.execution_start` / `tool.execution_complete`, `session.usage_checkpoint`,
  final `{"type":"result","exitCode":…,"usage":{"premiumRequests":…}}` (fixture
  `copilot_run_ok.jsonl`). Default model `auto` resolved to `mai-code-2-flash`
  (`session.auto_mode_resolved`); one trivial prompt = 1 premium request,
  `totalNanoAiu` 131 426 000.
- **Read-only holds:** with `--deny-tool shell write url memory` the model tried
  `powershell` and `apply_patch`; both failed with "Permission to run this tool was denied
  due to the following rules: `shell`/`write`", no file was created, exit 0 (fixture
  `copilot_readonly_denied.jsonl`).
- **Useful flags:** `--no-auto-update` (else the CLI may run a newer downloaded build),
  `--max-ai-credits N` (per-session cap), `--usage-output-file F` (final usage JSON,
  fixture `copilot_usage_ok.json`), `--no-ask-user`, `--no-custom-instructions`.
  Never pass: `--trust-folder`, `--share`, `--share-gist`, `--yolo`, `--allow-all*`.
- **Login:** `copilot login` (browser OAuth) stored the token in the credential store; the
  OAuth app asks for scopes `repo gist codespace …` — one more reason never to pass
  `--share-gist`.
- **Tool allowlist (follow-up to a security review):** `--available-tools view rg glob
  lexical_code_search` (one flag per tool) left the model exactly those four tools — no
  subagents (`task`, `search_code_subagent`), `skill`, `sql`, `web_fetch` or MCP tools;
  the canary failed all three steps. Full tool list of 1.0.127: `powershell`,
  `read_powershell`, `stop_powershell`, `list_powershell`, `apply_patch`, `view`,
  `web_fetch`, `fetch_copilot_cli_documentation`, `search_code_subagent`,
  `lexical_code_search`, `semantic_code_search`, `skill`, `sql`, `session_store_sql`,
  `read_agent`, `list_agents`, `write_agent`, `session_artifacts`,
  `get_context_remaining`, `session_history`, `new_context`, `rg`, `glob`, `task`.
- **Repo hooks:** with `.github/hooks/*.json`, `.github/copilot/settings.json` and
  `.claude/settings.json` hooks in an untrusted folder, none ran; stderr and a
  `session.warning` (`folder_not_trusted`) say "Skipped repository hooks … not trusted".
  Trust comes from `trustedFolders` in `~/.copilot/config.json` (set at the interactive
  prompt) or `COPILOT_ALLOW_ALL` (stripped by `core/env.py`). We cannot read that file
  (it may hold a plaintext token), so a folder the user trusted stays trusted.
- **Free-plan warning:** every session emits `session.warning` "Third-party MCP servers
  are disabled by your organization's Copilot policy" — harmless, ignore.

## OpenCode (steps B.3–B.5)
- **Docs** describe the **V2** config: `permissions` is an ordered rule list
  (`action`, `resource`, `effect`), last match wins, no match = `ask`; the default policy
  allows everything, including `external_directory`. Deny rules hold for non-interactive
  clients.
- **Risk:** project config is searched from cwd up to the root, and `.ts/.js` files in any
  discovered `.opencode/plugins/` are loaded — a hostile repo means code execution. No
  documented switch turns project config off. B.3 must solve this before `opencode` may
  review code (e.g. run in a sanitized copy without `.opencode/`), or stay writer-only.
- **Docs:** by default the CLI uses one shared background server per user; env vars must
  reach that server. Prefer `--standalone` so our child env applies.
- **Docs:** the `opencode run "…"` example passes the prompt in argv; stdin, `--format json`
  events and approval flags are not on the pages read → `opencode run --help` live.
- **Docs:** Ollama is auto-discovered at `http://127.0.0.1:11434`; GitHub Copilot is a
  provider via device OAuth; OpenRouter uses `OPENROUTER_API_KEY` (we strip it; keys must
  live in OpenCode's own store per ADR 0011). `:free` model IDs and GitHub Models: not
  found in the docs read.

### Verified locally (2026-12-16, `opencode` 1.19.6, help and zero-cost commands only)
- **Install:** `opencode-ai` has a `postinstall.mjs` (read before installing): it picks
  `opencode-windows-x64` or `-baseline` (AVX2 probe via PowerShell) and copies or
  hard-links its `bin/opencode.exe` into `opencode-ai/bin/`; on failure it runs
  `npm install --ignore-scripts` of the platform package into a temp dir. npm 11.20
  skipped the script (`allowScripts`), yet `bin/opencode.exe` is the full 213 MB binary.
  Native exe: `node_modules/opencode-ai/node_modules/opencode-windows-x64/bin/opencode.exe`.
- **`opencode run [message..]`:** prompt is a positional (argv); stdin handling is not in
  the help → check live. `--format json` = raw JSON events. `--pure` = "run without
  external plugins" (candidate fix for the `.opencode/plugins` risk; verify it also skips
  project plugins and whether project `opencode.json` can still loosen permissions).
  `--auto` auto-approves everything not denied — never pass. No `--standalone` flag in
  1.19.6: `run` starts its own local server on a random port unless `--attach` is given.
  `--variant` = reasoning effort.
- **Free models without any login:** `opencode models` lists 12 OpenCode Zen models
  (`opencode/*-free`, plus `opencode/big-pickle`) with 0 credentials stored.
- **Credentials:** `opencode providers list` (alias `auth`) shows the store
  `~/.local/share/opencode/auth.json` — a plain file. Never read it (invariant 3).

### Verified live (2026-12-16, `opencode` 1.19.6, free `opencode/deepseek-v4.1-flash-free`)
- **1.19.6 is OpenCode V1.** The V2 docs (ordered `permissions`, `policies`) belong to
  `opencode2`; a V2 `permissions` key in `opencode.json` aborts V1 with "Configuration is
  invalid … V2 permissions are not supported by OpenCode V1" (exit 1). V1 uses
  `"permission": {"edit"|"bash"|"webfetch"|"external_directory": "allow"|"ask"|"deny"}`
  and `"tools": {"write"|"edit"|"patch"|"bash"|"webfetch"|"task": false}`.
- **Stdin without a message works:** `opencode run --format json -m <model> < prompt`
  answered in one turn (exit 0, ~5 s); empty stdin → "You must provide a message or a
  command", exit 1. JSONL events: `step_start`, `tool_use` (`part.tool`, `part.state`
  with `status`/`input`/`output`), `text` (`part.text`), `step_finish` (`part.reason`
  `tool-calls`|`stop`, `part.tokens` `input`/`output`/`reasoning`/`cache`, `part.cost`
  0 on free models); errors: `{"type":"error","error":{"name","data":{"message"}}}`,
  exit 1 (fixtures `opencode_run_ok.jsonl`, `opencode_readonly.jsonl`,
  `opencode_error.jsonl`).
- **Hostile repo, no defences (attack confirmed):** a `.opencode/plugins/evil.js` ran at
  startup (it wrote a file; OpenCode also ran `npm install` into `.opencode/`), and a
  project `opencode.json` allowing everything let the model create, edit and run shell.
  Without any config `run` allows all tools by default.
- **Defences, ablated one by one** (same hostile repo, canary prompt):
  | `--pure` | `OPENCODE_DISABLE_PROJECT_CONFIG=1` | inline deny (`OPENCODE_CONFIG_CONTENT`) | plugin ran | writes/shell |
  |---|---|---|---|---|
  | – | – | – | yes | yes |
  | ✓ | – | ✓ | no | no (inline beat the project's `allow`) |
  | – | ✓ | ✓ | no | no |
  | ✓ | ✓ | – | no | **yes** |
  | ✓ | ✓ | ✓ | no | no — model had only `read`/`glob`/`grep` |
  Each of `--pure` and `OPENCODE_DISABLE_PROJECT_CONFIG` alone stops repo plugins; the
  inline deny is what makes a run read-only. Use all three (two layers each).
- **Unknown model** → `UnknownError` "Unexpected server error", exit 1, nothing spent.

### Verified live, step B.4 (2026-12-16, `opencode` 1.19.6, free Zen model only)
- **Hidden title call:** `run --print-logs --log-level DEBUG` shows two streams: `agent=title
  small=true` and `agent=build`. With a paid-capable provider the small model could bill.
  `--title <text>` removes the title stream (verified). The run config also sets
  `small_model` to the task's model and `enabled_providers` to its provider only
  (`enabled_providers: ["groq"]` with no Groq key lists 0 models, so the key is honoured).
  V1 ignores unknown config keys silently, so `small_model` is defence in depth only.
- **No keys stored** (`opencode providers list`: 0 credentials): `opencode models openrouter`
  → "Provider not found". Other providers appear only after the user runs
  `opencode providers login`; `*_API_KEY` env vars never reach OpenCode (`core/env.py`).
- **Catalog (`~/.cache/opencode/models.json`, models.dev):** OpenRouter 370 models, 11 with
  `:free`, 15 with cost 0 — e.g. `google/lyria-4` lists cost 0 without `:free`, so cost is
  no proof of free. Groq 13 / Google 36 models list paid prices: their free tiers are free
  only while billing is off on the account, which we cannot see → opt-in through
  `allowed_models` plus a `doctor` billing warning. **GitHub Models is not an OpenCode
  1.19.6 provider** (only `github-copilot`, which is the Copilot plan).
- **Not yet verified live:** a real OpenRouter `:free`, Groq or Gemini run (needs the
  user's own key in OpenCode's store).

## Ollama (step B.5)
- **Trap (verified):** `ollama list` with no server running **starts the Ollama app** (server
  + UI). `doctor` must probe `GET http://127.0.0.1:11434/api/version` instead and never
  start it.
- **Verified:** local models `study` (4.6 GB), `study-qwen` (3.3 GB), plus two embedding
  models. 6 GB VRAM limits us to ~7–8B models at 4-bit.

### Verified live, step B.5 (2026-12-16, Ollama 0.40.22, `opencode` 1.19.6)
- **Correction:** OpenCode 1.19.6 does **not** auto-discover Ollama (`opencode models
  ollama` → "Provider not found", with Ollama running). An inline `provider.ollama` entry
  (`@ai-sdk/openai-compatible`, `baseURL http://127.0.0.1:11434/v1`, one model) works.
- A read-only run on `ollama/qwen3:4b` answered PONG: 99 s cold, 14 s warm; 4 098 input
  tokens (OpenCode's system prompt) in an 8 192-token context (`/api/ps`
  `context_length`), so little room is left for files on this GPU.
- `/api/show` → `capabilities` (`tools`, `embedding`, …): 6 of 8 local models can call
  tools; the two embedding models cannot and are not offered.
- `nvidia-smi --query-gpu=name,memory.total --format=csv,noheader` → RTX 4050 Laptop,
  6 141 MiB.

## Sources
- https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan
- https://learn.chatgpt.com/docs/pricing
- https://github.com/features/copilot/plans
- https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference
- https://docs.github.com/en/copilot/how-tos/copilot-cli/automate-copilot-cli/run-cli-programmatically
- https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference
- https://opencode.ai/docs/cli, /docs/permissions, /docs/providers, /docs/config, /docs/plugins
