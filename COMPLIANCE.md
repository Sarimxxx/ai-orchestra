# Compliance

ai-orchestra runs the vendors' **own, unmodified command-line tools** on **your own
logins** (paid or free plans, local Ollama models via OpenCode, or API keys kept inside
OpenCode's own store — ADR 0011), on your own machine, under your supervision. It never
sees, stores or forwards a credential, and it talks directly only to your local Ollama
server (`http://127.0.0.1:11434`) — never to a vendor's servers.

This page maps each rule to the vendors' published terms, as **read on 2026-12-14**. It
summarizes public text and is **not legal advice**. Terms change, so read the current versions
before relying on this, especially before automated or high-volume use.

## What ai-orchestra does and does not do

| Rule (enforced in code) | Where | Test |
|---|---|---|
| Launches only the official `claude`, `codex`, `agy`, `copilot` and `opencode` binaries, unmodified, through their documented flags (plus local Ollama reached through OpenCode) | `core/resolve.py`, `providers/*` | `test_resolve.py`, `test_providers_contract.py` |
| Never reads OAuth tokens, keyrings, `auth.json` (including OpenCode's `~/.local/share/opencode/auth.json`) or session files; each CLI authenticates itself | ADR 0001, ADR 0011 | `test_env.py` (no credential variable reaches a child) |
| Strips API keys and session markers from every child environment (`*_API_KEY`, tokens, credentials), so a child cannot pick up ambient keys; OpenCode provider keys live only inside OpenCode's own store | `core/env.py`, ADR 0011 | `test_env.py` |
| Never spoofs `CLAUDE_CODE_ENTRYPOINT` or other client identifiers | `core/env.py` (denied, never set) | `test_env.py` |
| Each CLI runs its own agent loop on a whole task; ai-orchestra is not a raw-model proxy and never executes a model's tool calls | ADR 0001 invariant 4 | by design |
| One account per vendor, the user's own; no sharing, pooling or rotation | ADR 0001 invariant 5 | by design |
| By default (`allow_paid = false`, user file only), excludes `blocked_models` (e.g. Fable on Claude Pro), blocks pools whose CLI reports paid-overflow credits, and parks exhausted pools until reset. Only explicit `allow_paid = true` in the user config lets an exhausted pool stay usable (state `save`, ranked low) on the CLI's own overflow; `budget`, `claude_reserve`, `codex_reserve` and `blocked_models` still block. For Copilot, optional user-only `max_ai_credits` sets `--max-ai-credits` per task | ADR 0002 addendum, `routing/pools.py`, `core/config.py` | `test_routing.py`, `test_bench.py` (pause on quota) |
| Local, interactive tool; no daemon, no server for other people | ADR 0001 invariant 7 | by design |
| Web chats are reached only by a person copying text (manual relay); no browser automation | ADR 0008 | `test_manual.py` |
| Nested runs are refused, so a plugin cannot loop agents into each other | ADR 0008 | `test_cli.py` |

## Vendor terms (as read on 2026-12-14)

### Google Antigravity — [Additional Terms](https://antigravity.google/terms), section 6; [FAQ](https://antigravity.google/docs/faq)
- **Permitted:** running the unmodified Antigravity harness through its supported
  interfaces. Section 6 and the FAQ both list headless CLI use (`agy -p`) and
  "calling it as a tool or subagent from another harness".
- **Prohibited:** using Antigravity entitlements or credentials (such as OAuth tokens)
  directly in third-party software outside the official runtime; modifying or bypassing the
  runtime; repurposing it as a raw model proxy for an external agent loop; sharing, pooling
  or reselling entitlements.
- **Consequence:** a violation may suspend Antigravity access. The terms say this does not
  affect the wider Google account.
- **How ai-orchestra fits:** it calls the unmodified `agy` in headless mode as a subagent
  for whole tasks and never touches its credentials.
- Note: some forum answers claim that calling `agy` from another vendor's agent is not
  allowed. The current terms and FAQ say the opposite. The forum posts are not official
  interpretations.

### Anthropic Claude Code — [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- Subscription (OAuth) sign-in is meant for ordinary use of Claude Code and Anthropic's own
  apps by the plan's purchaser.
- **Prohibited for third-party developers:** offering Claude.ai login in their own
  products, routing requests through consumer-plan credentials on users' behalf, or
  collecting, storing or intermediating Claude credentials or session tokens.
- **Explicitly not prevented:** an end user signing in to the **unmodified** Claude Code
  binary with their own subscription. Products that run Claude Code must not modify it.
- Plan limits assume "ordinary, individual usage".
- **How ai-orchestra fits:** you sign in to `claude` yourself; ai-orchestra starts that
  binary and never handles the login. Claude is used sparingly by design: a reserve of the
  5-hour window stays for your own work (`routing.claude_reserve`), and Claude is the last
  choice for workers and critics.
- **Your judgement:** long unattended benchmark runs are not "ordinary, individual usage".
  Keep `orchestra bench` runs small (`--smoke`) or leave Claude out
  (`--arms orchestra,solo:codex,solo:antigravity`, `--exhausted claude-code`).

### OpenAI Codex — [Using Codex with your ChatGPT plan](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan); [Terms of Use](https://openai.com/policies/row-terms-of-use/) (effective 2026-01-01)
- Codex CLI signs in with your ChatGPT account. Business and Enterprise workspaces fall
  under their services agreement instead of the consumer Terms of Use.
- **Prohibited (Terms of Use):** sharing account credentials or making the account available
  to others; automatically or programmatically extracting data or output; circumventing
  rate limits or protective measures; modifying, selling or distributing the services.
- Neither page addresses local scripts that run the CLI non-interactively. The help article
  has no Codex-specific rule on this point.
- **How ai-orchestra fits:** one account, your own; the CLI's documented `exec` mode; quota
  is read only through the CLI's own interface; work is parked at the limit, never pushed
  past it. "Programmatically extract output" is aimed at scraping. Running the tool's own
  non-interactive mode is, in our reading, ordinary CLI use. That is our interpretation,
  not OpenAI's.

### GitHub Copilot CLI (`copilot`)
- Verified on `copilot` 1.0.127 with Copilot Free (2026-12-16; see `providers/copilot.py`).
- **How ai-orchestra fits:** runs the unmodified binary with `--no-auto-update`,
  `--no-ask-user`, `--disable-builtin-mcps`, read-only `--available-tools` and
  `--deny-tool` rules; never passes `--trust-folder`; never reads Copilot's credential
  store. Write mode allows edits inside the worktree only (live canary 2026-12-23).
- **Quota and billing:** `copilot` exposes no login-status, model-list or quota command.
  `orchestra doctor` reminds you to keep additional paid usage off in Copilot settings
  (budget `$0`); optional user-only `max_ai_credits` passes `--max-ai-credits` as a hard
  per-task ceiling (counting included credits too).
- **Terms:** not yet reviewed separately on this page — check GitHub's current Copilot
  terms before automated or high-volume use.

### OpenCode (`opencode`)
- Verified on `opencode` 1.19.6 (OpenCode V1, 2026-12-16; see `providers/opencode.py`).
- **How ai-orchestra fits:** runs the unmodified binary with
  `OPENCODE_DISABLE_PROJECT_CONFIG=1`, `--pure`, inline `OPENCODE_CONFIG_CONTENT` and
  `--title` (preventing hidden small-model calls). `~/.local/share/opencode/auth.json` is
  never read, and `core/env.py` strips `*_API_KEY` from every child environment. Write
  mode allows edits inside the worktree only (live canary 2026-12-23).
- **Models and keys:** free-by-id models (`opencode/*-free`, `openrouter/*:free`) run by
  default; any other provider/model requires user-only `[providers.opencode] allowed_models`
  and uses the key stored inside OpenCode itself (`opencode providers login`).
  `orchestra doctor` warns you to keep billing disabled on those accounts.
- **GitHub Models:** not an OpenCode 1.19.6 provider and shut down (removed from ADR 0011).
- **Terms:** not yet reviewed separately on this page — check OpenCode's and each upstream
  key provider's current terms before automated or high-volume use.

### Ollama (local models via OpenCode)
- Verified on Ollama 0.40.22 with `opencode` 1.19.6 (2026-12-16; see `providers/ollama.py`).
- **How ai-orchestra fits:** runs locally on `http://127.0.0.1:11434` (fixed loopback,
  proxies bypassed). Metadata queries use `/api/version`, `/api/tags` and `/api/show`
  only. Cloud tags (`*-cloud` or `remote_host`/`remote_model`) are refused, so requests
  stay on your own machine and spend no vendor account or quota.

## If a vendor objects

Turn that provider off (`[providers.<name>] enabled = false`). ai-orchestra keeps working with
the others. Please report changed terms in an issue so this page can be updated.
