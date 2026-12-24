# orchestra plugin

Skills for Claude Code, Codex and Antigravity that call the local
[`orchestra`](../README.md) CLI. The plugin contains instructions only: no hooks, no MCP
server, no code. Every action goes through `orchestra`, which launches the official CLIs
on your own logins (paid or free plans, local models, or keys kept inside OpenCode —
ADR 0011). For typed tools instead of skills, register `orchestra mcp`
as an MCP server (see the main README, "As an MCP server").

| Skill | What it does | Spends quota |
|---|---|---|
| `ask` | one task to one agent, routed by quota | yes |
| `council` | 2–3 independent answers from different vendors + synthesis | yes |
| `review` | blind review of a diff by another vendor | yes |
| `run` | verify-first workflow on a new branch in a worktree (explicit only) | yes |
| `status` | quota left in every pool | no |
| `doctor` | binaries, logins, env safety | no (`--deep`: a little) |

Requirements: `orchestra` on `PATH` (`pip install -e .` in the repository) and the CLIs
you use configured with your own plan or local model (ADR 0011).

Install from a local checkout (`<repo>` is the path of this repository):

| Host | Install | Remove |
|---|---|---|
| Claude Code | `claude plugin marketplace add <repo>` then `claude plugin install orchestra@ai-orchestra` | `claude plugin uninstall orchestra@ai-orchestra`, `claude plugin marketplace remove ai-orchestra` |
| Codex | `codex plugin marketplace add <repo>` then `codex plugin add orchestra@ai-orchestra` | `codex plugin remove orchestra@ai-orchestra`, `codex plugin marketplace remove ai-orchestra` |
| Antigravity | `agy plugin install <repo>/plugin` | `agy plugin uninstall orchestra` |

Nested calls are refused: an agent that ai-orchestra itself launched cannot call
`orchestra` again (`ORCHESTRA_DEPTH`), so installing the plugin in every CLI cannot cause
recursion.
