---
name: doctor
description: Check that ai-orchestra can use configured coding-agent CLIs (Claude Code, Codex, Antigravity, Copilot, OpenCode) safely - binaries, versions, logins/plans, quota, and that no API keys leak to the CLIs. Use when orchestra commands fail or after installing or updating a CLI.
---

# orchestra doctor

1. Run `orchestra doctor --json` (free: it spends no quota).
2. Report every check whose `status` is `fail` or `warn` with its `detail`, then a
   one-line summary of the rest. Show the `overage` reminders once.
3. `orchestra doctor --deep` also asks each CLI to break read-only mode with a canary and
   spends a little quota: run it only if the user asks.
4. If `orchestra` itself is not found, the CLI is not installed or not on `PATH`.
