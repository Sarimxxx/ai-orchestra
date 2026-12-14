# ADR 0008 — One plugin for three hosts; manual relay for web chats

- Status: accepted (2026-12-14)

## Context
ai-orchestra should be callable from inside Claude Code, Codex and Antigravity, not only
from a terminal. The three CLIs each have a plugin system. Web subscriptions (chatgpt.com,
gemini.google.com, claude.ai) have no CLI at all, and driving their sites would break
ADR 0001 (no scraping, no session reuse).

Verified on 2026-12-14 (claude 2.1.346, codex-cli 0.177.4, agy 1.5.30):
- Claude Code reads `.claude-plugin/plugin.json` and a `.claude-plugin/marketplace.json`
  with relative `source` paths; `claude plugin validate --strict` checks both.
- Codex looks for `.codex-plugin/plugin.json`, then **falls back to
  `.claude-plugin/plugin.json`**, and finds marketplaces at `.claude-plugin/marketplace.json`
  too. It has no validator; `codex debug prompt-input` shows the skills the model sees.
- Antigravity loads `.antigravity-plugin/plugin.json` (or `plugin.json` at the root). A
  Claude-only plugin is converted on `agy plugin install` but fails `agy plugin validate`;
  its marketplace parser rejects Claude's string `source` values.

## Decision
- **One plugin, three hosts.** `plugin/` holds skills only (`ask`, `council`, `review`,
  `run`, `status`, `doctor`): no hooks, no MCP server, no code. Each skill tells the host
  agent to call the local `orchestra` CLI with `--json`, task text on stdin. Manifests:
  `plugin/.claude-plugin/plugin.json` (Claude Code and Codex) and an identical
  `plugin/.antigravity-plugin/plugin.json`; a unit test keeps them equal. The repository
  root carries `.claude-plugin/marketplace.json`; Antigravity installs the directory.
- `run` writes a branch, so it is never model-invoked in Claude Code
  (`disable-model-invocation`); Codex ignores that flag, so the skill text also restricts
  it to explicit requests.
- **No recursion.** Every child process gets `ORCHESTRA_DEPTH` = ours + 1 (computed, not
  overridable). Commands that hand work to an agent (`ask`, `council`, `review`, `run`
  without `--dry-run`, `doctor --deep`) refuse to run at depth ≥ 1, so an agent we
  launched cannot call us again through its plugin. A malformed value counts as nested.
- **Manual relay** (`providers/manual.py`): the prompt is written to
  `<state>/relay/<id>.prompt.md`, a person pastes it into any web chat and saves the reply
  as `<id>.answer.md`. Read-only (write access is a policy error), opt-in
  (`[providers.manual] enabled = true`, user config only), never a routing candidate (it
  is rejected in `routing.tiers`), skipped by `status` and the canary. Structured answers
  are taken from bare or fenced JSON and validated like any agent output.

## Consequences
- Installation from a local checkout works in all three CLIs (live tests:
  `pytest -m live tests/live`, run in throwaway `CLAUDE_CONFIG_DIR` / `CODEX_HOME`;
  Antigravity is validated only, because it has no such switch).
- The plugin depends on `orchestra` being on `PATH`; skills say what to do when it is not.
- Host shells time out (Claude's Bash tool: 10 minutes at most), so skills ask for
  background execution of councils and runs.
- Inside a host's read-only sandbox, nested CLIs may lack network or write access; the
  failure is reported, not worked around.
- The manual relay blocks until the answer file appears (default 30 minutes), so it is
  for terminal use; the skills never select it.
