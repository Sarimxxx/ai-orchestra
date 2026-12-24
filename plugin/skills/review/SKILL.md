---
name: review
description: Get a blind code review of the current changes from an agent of a different vendor than the one that wrote them (Codex, Antigravity or Claude Code). Use before committing or merging, or when the user asks for an independent review of a diff.
---

# orchestra review

The critic sees only the diff (plus an optional spec and test log), never who wrote it,
and must come from another vendor than the author. Read-only.

## Steps

1. Choose what to review, in the repository:
   - uncommitted changes, new files included: no flag (default);
   - staged changes: `--staged`;
   - a branch: `--base main` (reviews `main...HEAD`);
   - a saved diff: `--diff-file <path>`.
2. Say who wrote the change so the critic is independent: `--author claude` when you
   (Claude) wrote it, `--author codex` or `--author agy` otherwise.
3. Run:

   ```bash
   orchestra review --json --author claude --base main
   ```

   Optional: `--spec "<what the change should do>"` or `--spec @spec.md`,
   `--test-log <file>`, `--critics codex,antigravity`, `--fail-on high`.
4. It can take several minutes: run it in the background or with a long timeout.
5. Read the JSON: `findings[]` (`severity`, `file`, `line`, `title`, `detail`,
   `suggestion`, `critics`) and `critics[]` (`verdict`, `summary`, `ok`, `error`).
   Exit code 1 means a finding reached `--fail-on`. List findings by severity with
   `file:line`, then verify each one against the code before fixing: critics can be
   wrong.

## Rules

- Exit code 2 with "nested runs are refused": do not retry; tell the user.
- "nothing was sent" means the diff holds a possible secret. Tell the user which file; do
  not work around it with another diff.
- Never review with a critic from the author's own vendor.
