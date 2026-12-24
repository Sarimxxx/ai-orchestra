# ADR 0001 — Subscriptions only

- Status: accepted (2026-12-13); amended by [ADR 0011](0011-own-logins-free-paid-local-keys.md)

## Context
The official CLIs can authenticate either with a consumer subscription (Claude Pro,
ChatGPT plan, Google AI Pro) or with API keys billed per token. Several of them silently
prefer an API key when one is present in the environment: in `claude -p`,
`ANTHROPIC_API_KEY` always overrides the subscription, and `claude --bare` accepts
nothing but an API key. A Claude Code session also exports dozens of `CLAUDE_CODE_*`
variables (including `CLAUDE_CODE_SIMPLE`) that a nested `claude` would inherit.

## Decision
- Child processes receive an environment built from an explicit **allowlist**
  (`orchestra.core.env.build_child_env`). Anything that looks like a credential or a
  session marker (`*_API_KEY`, `ANTHROPIC_*`, `CLAUDE_CODE_*`, `CLAUDECODE`, `OPENAI_*`,
  `GEMINI_*`, `GOOGLE_API_KEY`, `SSH_*`, `*TOKEN*`, `*SECRET*`, …) is dropped even if it
  were allowlisted.
- Forbidden flags: `claude --bare`, `codex --oss`, any API-key login.
- `orchestra doctor` (phase 2) verifies that each CLI is signed in with a subscription:
  `claude auth status` → `claude.ai`, `codex login status` → ChatGPT,
  `agy login --status` → Google OAuth.

## Consequences
- Users with corporate proxies keep working: proxy and CA-bundle variables are allowlisted.
- A user who *wants* API billing cannot get it through ai-orchestra. That is intended.
