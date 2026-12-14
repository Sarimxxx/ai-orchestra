---
name: council
description: Ask two or three agents from different vendors (Codex, Antigravity, Claude Code) the same question independently, then get a synthesis of agreements, disagreements and risks. Use for design decisions, trade-offs or questions where a second and third opinion matter.
---

# orchestra council

Each member answers on its own (no debate, no shared context); a synthesizer then
compares the answers. Everything is read-only.

## Steps

1. Phrase one self-contained question: members see only this text and the working
   directory.
2. Run it with the question on **stdin**:

   ```bash
   orchestra council --json - <<'QUESTION'
   <the question>
   QUESTION
   ```

   ```powershell
   @'
   <the question>
   '@ | orchestra council --json -
   ```

   Options: `--size 2|3` (routed members), `--members codex,antigravity` (explicit
   roles `provider[:model][@effort]`), `--synthesizer auto|none|<role>`.
3. It runs several agents and can take 5–15 minutes: run it in the background or with
   your longest command timeout.
4. Read the JSON: `members[].answer` (`answer`, `confidence`, `key_points`, `risks`) and
   `synthesis` (`agreements`, `disagreements`, `risks`, `recommendation`). Present the
   recommendation, then where the members disagree. Members that failed have `ok:
   false` and an `error`; say so instead of hiding it.

## Rules

- Exit code 2 with "nested runs are refused": do not retry; tell the user.
- Do not add `manual` to `--members` from here: it waits for a person.
