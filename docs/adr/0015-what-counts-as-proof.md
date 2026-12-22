# ADR 0015 — What counts as proof

- Status: accepted (2026-12-22)
- Extends: [ADR 0007](0007-verify-first-run-engine.md) (claims have zero weight),
  [ADR 0012](0012-parallel-runs-and-run-control.md) (races)

## Context
ADR 0007 says that tests, not agents, decide success. The code did not always say when no
test had decided anything:

- With no verification command, `VerifyResult.passed` was true and the window drew
  "✓ Checks passed".
- If the critic then failed too (a spent limit), a run that nothing had checked ended as
  `done`, exactly like a tested and reviewed one.
- A race with one finisher reported "decided by tests" even when no test existed.
- The opposite error: pytest's exit code 5 ("no tests collected") counted as failing tests,
  so a Python project without tests went through repair rounds that could not help.

A tool whose main claim is an honest "done" has to say what stands behind it.

## Decision

### Four levels
A finished writing run has a `proof`, stored in `run_meta`:

| `proof` | Meaning |
|---|---|
| `tests+review` | tests ran and passed, and a critic of another vendor reviewed the change |
| `tests` | tests ran and passed; nobody reviewed the change |
| `review` | a critic reviewed the change; no test ran |
| `none` | nothing checked the result |

Runs that failed, were cancelled or wrote nothing (`plan`, `research`) have no `proof`
(`null`): their status says it all.

### What counts
- **Tests** count when every verification command passed and at least one of them ran tests.
  pytest and unittest exit code 5, a summary with skipped tests only, and the "no tests"
  output of `go test`, `cargo test` and Maven mean that none ran.
- **A review** counts when a critic returned a valid answer and no finding reached
  `verify.fail_on` (otherwise the run is not `done`). Weaker findings are shown and do not
  lower the level.
- **Only evidence about the final code counts.** A check or a review made before the last
  edit proves nothing about the result. The evidence is tied to the content (git tree) that
  was checked and reviewed, so a check that rewrites files, or a person who edits the
  worktree before the commit, loses it. Checks that wrote files run once more on the result.
- **The proof belongs to one commit**, stored as `proof.commit`. `merge` merges exactly the
  commit it looked at, and a branch that moved since counts as `none`.

### No test ran
- It is neither a pass nor a failure: no repair rounds, no "checks passed".
- It is a failure when there should be a test: the project had pytest or unittest files
  before the run, the verification commands themselves disappeared, or the mode has a `tests` or `expect-fail` step. Otherwise deleting the tests would be the
  cheapest way out of a red run.
- `refactor` still refuses to start without a test that ran, unless there is no verification
  command at all.

### A failed critic
It is replaced once per run. The replacement never comes from the author's vendor or from
the failed critic's quota pool; another vendor is preferred to another pool of the same one.
A critic fixed in `[roles]` is replaced too, as in a handoff. If the replacement fails as
well, the run goes on and its `proof` has no `review`. The exception: if the last critic
that answered had blocked the change, nobody has confirmed the repair, so the run fails with
those findings and `--resume` asks a critic again.

### `none` is not a failure
The run stays `done`, exit code 0, and its branch is committed: a project without tests and
a user without a second vendor must still be able to work. What changes is what is claimed:
- the CLI, `--json`, the history, the commit message and the window all show the level;
- `application.branches.merge` refuses `none` unless the caller passes `accept_unproven`,
  and the window asks for that in a second question of its own;
- a run with no record (made before this ADR) is treated like `none`: fail closed;
- a lone finisher of a race without tests wins by `walkover`.

## Consequences
- `verification.passed` in `run --json` is now false when no test ran. The new
  `verification.outcome` (`passed`, `failed`, `no-tests`) tells the cases apart.
- Scripts that need tested work should check `proof`, not only the exit code.

## Limits
- `tests` means "the tests that exist passed", not "the tests are good". An agent can still
  weaken a test or the script behind `npm test`; freezing the checks is the next step of
  phase 16.
- Exit code 0 of any other tool (a custom command, `npm test`, `dotnet test`, Gradle)
  is trusted, even if it ran zero tests.
- "The project had test files" goes by the default names (`test_*.py`, `*_test.py`).
  With custom names, deleting every test gives `review` or `none`, not a failure.
- After a handoff the critic may come from the stuck worker's vendor (ADR 0007), so it may
  see some of its own vendor's lines.
