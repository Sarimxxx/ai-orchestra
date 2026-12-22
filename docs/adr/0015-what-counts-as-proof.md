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
| `review` | a critic reviewed the change; no test backs it |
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
  commit the person agreed to, and a branch that moved since the run counts as `none`.

### No test ran
- It is neither a pass nor a failure: no repair rounds, no "checks passed".
- It is a failure when there should be a test: the project had pytest or unittest files
  before the run, or the mode has a `tests` or `expect-fail` step. Otherwise deleting the tests would be the
  cheapest way out of a red run.
- The verification commands found before the first edit are stored and always run. An edit
  can add a check; removing `pyproject.toml` or `package.json` does not remove one. A task
  that drops a whole toolchain on purpose needs `[verify] commands`.
- `refactor` still refuses to start without a test that ran, unless there is no verification
  command at all.

### The reproduction is locked
- The test that a `repro` step wrote is put back before every check, so the fix cannot weaken
  it. Whatever else that step changed is undone: the test must fail with the code as it was.
- Test files are told apart by path (`scope.py`). With an unusual name, a new file is locked
  all the same; a reproduction inside a file that already existed cannot be, because the fix
  has to change that file, so a person decides.
- The lock holds against a person as well: a wrong reproduction needs a new run.

### Modes that write no code
`test` and `docs` promise to leave the code alone. A change to any other file needs a
person's yes. `docs` runs the checks too; when they fail, they run once more on the code from
before the run. If they were red already, documentation cannot repair them: no repair rounds,
and no `tests` in the `proof`.

### A failed critic
It is replaced once per run. The replacement never comes from the author's vendor or from
the failed critic's quota pool; another vendor is preferred to another pool of the same one.
A critic fixed in `[roles]` is replaced too, as in a handoff. If the replacement fails as
well, the run goes on and its `proof` has no `review`. The exception: if the last critic
that answered had blocked the change, nobody has confirmed the repair, so the run fails with
those findings and `--resume` asks a critic again.

A change too large to review (over 400,000 characters without the content of lock files)
is different: its size is the worker's doing and must not switch the review off. A person
decides whether to go on without a review; with nobody to ask the run stops and keeps its
worktree for `--resume`.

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
- `tests` means "the tests that exist passed", not "the tests are good". The reproduction of
  `fix` mode is locked, but an agent can still weaken an older test, the script behind
  `npm test`, or what steers the runner (`conftest.py`, `pytest.py`). Running the original
  tests is the next step of phase 16.
- If an edit makes every test skip, the level drops to `review` or `none`, but the run does
  not fail: a project whose tests all skip on this machine looks the same. Telling them
  apart needs a run of the original tests (phase 16, step 6).
- The proof covers what git records. The checks run in the worktree, so a file git ignores
  (a generated module, a local config) can make them pass while the commit lacks it. Only a
  run in a clean worktree shows that (phase 16, step 6); dropping the proof for any ignored
  file would drop it for every build directory.
- Exit code 0 of any other tool (a custom command, `npm test`, `dotnet test`, Gradle)
  is trusted, even if it ran zero tests.
- "The project had test files" goes by the default names (`test_*.py`, `*_test.py`).
  With custom names, deleting every test gives `review` or `none`, not a failure.
- After a handoff the critic may come from the stuck worker's vendor (ADR 0007), so it may
  see some of its own vendor's lines.
