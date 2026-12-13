# ai-orchestra

> **Status: pre-alpha, under active development (phase 2 of 8 — providers).**
> `orchestra doctor`, `status` and `ask` work; routing and verify-first runs come next.

```powershell
orchestra doctor --deep   # binaries, subscription logins, quota, read-only canary
orchestra status          # live quota of every subscription pool
orchestra ask --provider codex --model gpt-6-luna "Explain this repo in one paragraph"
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

## Development

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

## License

MIT
