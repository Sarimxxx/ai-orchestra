---
name: run
description: Run a verify-first workflow (fix, refactor, test, docs, plan, research or auto) in an isolated git worktree on a new branch, with tests deciding success and a blind critic from another vendor. Use only when the user explicitly asks to delegate a whole coding task to ai-orchestra.
disable-model-invocation: true
---

# orchestra run

Creates a fresh `orchestra/<run>-<slug>` branch in its own worktree, lets one agent do
the work there, runs the verification commands, has another vendor review the diff,
repairs up to `--max-fixes` times and commits on that branch. It never touches the
user's checkout and never merges.

## Steps

1. Preview first and show the user what will happen:

   ```bash
   orchestra run --dry-run --json --mode fix - <<'TASK'
   <the task>
   TASK
   ```

2. After the user agrees, run the same command without `--dry-run`. Choose the mode:
   `auto`, `fix`, `refactor`, `test`, `docs`, `plan`, `research` (or a custom one from
   `orchestra modes`). Add `--verify "<command>"` (repeatable) when the project's checks
   are not detected automatically.

   ```powershell
   @'
   <the task>
   '@ | orchestra run --json --mode fix -
   ```

3. Runs can take 10–30 minutes: run it in the background.
4. Read the JSON: `status`, `proof`, `steps[]`, `branch`, `commit`, `worktree`, `review`,
   `notes`. Tell the user the `proof`: `tests+review`, `tests`, `review`,
   `tests-changed` (only the tests this run edited pass, not the original ones) or `none`
   (nothing checked the result). Never call the last two verified. On success give the user
   the branch and the command to inspect it (`git diff HEAD...<branch>`); merging is their decision. A stopped run can be
   continued with `--resume <run id>`.

## Rules

- Only on the user's explicit request; never merge, push or delete the branch yourself.
- Exit code 2 with "nested runs are refused": do not retry; tell the user.
