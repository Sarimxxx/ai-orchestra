---
name: status
description: Show how much quota is left in every configured provider pool (Claude Code, Codex, Antigravity, Copilot, OpenCode) and when each window resets, as seen by ai-orchestra. Use when the user asks about limits or before handing out a large task.
---

# orchestra status

Reads quota without spending any.

1. Run `orchestra status --json`.
2. For each entry report `provider`, the pool (`snapshot.pool`), each window's
   `used_fraction` and `resets_at`, and the router's `state` (`ok`, `save`, `blocked`,
   `burn`) with its `reason`. `fresh: false` means a cached value from the last run.
3. Keep it short: one line per pool.
