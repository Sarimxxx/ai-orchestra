# ai-orchestra

> **Status: pre-alpha, under active development (phase 6 of 8 — plugins).**
> The benchmark and full docs come next.

```powershell
orchestra init                       # commented config: roles, strategies, profiles
orchestra doctor --deep              # binaries, subscription logins, quota, read-only canary
orchestra status                     # live quota + pool state (burn/normal/save/blocked)
orchestra route --role critic --author codex    # who would be picked, and why
orchestra ask --tier quick "Explain this repo in one paragraph"   # routed automatically
orchestra --profile cheap council "Raise or return None?"         # independent answers
orchestra review --base main --author claude    # blind critic from another vendor
orchestra run --mode fix --dry-run "average() crashes on [1, 2, 3]"   # plan + cost, no changes
orchestra run --mode fix "average() crashes on [1, 2, 3]"   # failing test → fix → review → branch
orchestra config --sources           # effective settings and where each came from
```

ai-orchestra is a local, Windows-first orchestrator for the **official** AI coding CLIs —
Claude Code (`claude`), OpenAI Codex (`codex`) and Google Antigravity (`agy`) — running
**only on your own subscriptions**. It routes each task to the model whose subscription
window has room, verifies results with your tests and a blind cross-vendor review, and
measures quality per 1% of quota spent.

## Principles

- **Subscriptions only.** Child processes never see API keys; pay-as-you-go overflow
  (usage credits, workspace credits, AI credits) is never used.
- **Zero credential custody.** ai-orchestra never reads OAuth tokens or keyrings; the
  official, unmodified binaries handle all authentication.
- **Whole tasks, not a proxy.** Each CLI runs its own agent loop on a self-contained task.
- **Verify-first.** Tests decide, not model votes.
- **Native Windows.** No tmux, WSL or Electron; process trees are bound to Job Objects.

See [`docs/adr`](docs/adr) for the decisions behind these rules.

## Use it from Claude Code, Codex or Antigravity

The [`plugin/`](plugin) folder adds `/orchestra:ask`, `council`, `review`, `run`, `status`
and `doctor` skills to all three CLIs; they call the local `orchestra` command. Install
from this checkout (see [`plugin/README.md`](plugin/README.md) for removal):

```powershell
claude plugin marketplace add E:\path\to\ai-orchestra; claude plugin install orchestra@ai-orchestra
codex plugin marketplace add E:\path\to\ai-orchestra; codex plugin add orchestra@ai-orchestra
agy plugin install E:\path\to\ai-orchestra\plugin
```

An agent that ai-orchestra launched cannot call it again, so installing the plugin
everywhere is safe. Web chats join through the opt-in manual relay
(`[providers.manual] enabled = true`, then e.g. `--members codex,manual`): you paste the
prompt and save the reply to a file.

## Development

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

## License

MIT
