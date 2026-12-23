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

### Five levels
A finished writing run has a `proof`, stored in `run_meta`:

| `proof` | Meaning |
|---|---|
| `tests+review` | tests ran and passed, and a critic of another vendor reviewed the change |
| `tests` | tests ran and passed; nobody reviewed the change |
| `review` | a critic reviewed the change; no test backs it |
| `tests-changed` | tests ran and passed, but only as this run changed them: the original ones do not pass |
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
- It is a failure when there should be a test: the same checks ran a test, green or red, on
  the code from before the run, or the mode has a `tests` or `expect-fail` step. Otherwise
  deleting or skipping the tests would be the cheapest way out of a red run. This is asked for
  every check that ran no test, so another green check does not hide it.
- The verification commands found before the first edit are stored and always run. An edit
  can add a check; removing `pyproject.toml` or `package.json` does not remove one. A task
  that drops a whole toolchain on purpose needs `[verify] commands`.
- `refactor` still refuses to start without a test that ran, unless there is no verification
  command at all.

### The reproduction is locked
- It has to fail in a run of the tests that came to its end: code that ends pytest with exit
  code 0 or 5 reproduces nothing.
- The test that a `repro` step wrote is put back before every check, so the fix cannot weaken
  it. Whatever else that step changed is undone: the test must fail with the code as it was.
- Test files are told apart by path (`scope.py`). With an unusual name, a new file is locked
  all the same; a reproduction inside a file that already existed cannot be, because the fix
  has to change that file, so a person decides.
- The lock holds against a person as well: a wrong reproduction needs a new run.

### The original tests decide
An agent can turn a red check green without solving the task: delete or weaken a test, write
`"test": "exit 0"`, add a `conftest.py` that patches the code, or a `pytest.py` that Python
imports instead of pytest.
- `originals.py` finds such edits by path and content: changed older tests; new or changed files
  that only steer a runner (`conftest.py`, `pytest.ini`, `jest.config.*`, `Makefile`, `.npmrc` …);
  build files that run the tests (`pom.xml`, Gradle, `*.csproj`); the test sections of
  `package.json` (the scripts that the checks can start; all of them if a check is a program
  that may start any), `pyproject.toml`, `setup.cfg`, `Cargo.toml` and `deno.json`; scripts
  that a check command names; new top-level modules named like the runner or a standard module.
  Where a check runs what the project's files say (`make test`, `hatch run test`, `poe test`,
  `tox`), those files count too, and in `pyproject.toml` all of `[tool]`.
- If there is one and the checks are green, they run once more in a clean worktree: the new
  code with the tests and settings from before the run, plus the locked reproduction. New
  tests stay out, because they may need the new settings. A reproduction in an older test file
  runs twice, with the locked file and with the original one. Without such an edit there is no
  second run.
- If the originals pass, nothing changes. If not, the level is `tests-changed`: the critic is
  asked directly whether the task needs every edit (also with `critic = "on-failure"`), a person
  sees the names, a race does not count the racer as tested, and a merge needs the second yes.
  It is not a failure: a task that changes behaviour has to change its tests.
- In `refactor` it is one: that mode promises the same behaviour, so repair rounds start.
- A project without a test before the run has no originals. Its first tests count as `tests`
  only if the runner's output shows that some ran (pytest, unittest, Go, Cargo, Maven) and the
  change put no module in its place. A new `npm test` that exits with 0 gives `tests-changed`.
- `python -m pytest` starts through `pytest_run.py`: the real pytest is imported before the
  project is importable, and a plugin counts the passed tests into a file outside the
  worktree. A `pytest.py` of the project, a printed "1 passed" and an early `os._exit(0)` all
  end without a proof. `uv run python -m pytest` and the like count as well. pytest started in
  another way (`pytest`, `uv run pytest`, `coverage run -m pytest`) keeps its own command.
  There, and for unittest, Go and Cargo, the output has to show a test that ran: the project
  could print that too, so `python -m pytest` proves more.
- Files that git ignores can make checks pass too. If the worktree has any before the checks,
  apart from caches and reports (`__pycache__`, `coverage`, `*.log` …), the exact content to commit
  is checked in a clean worktree. If that fails, the checks do not count at all.

### Modes that write no code
`test` and `docs` promise to leave the code alone. A change to any other file needs a
person's yes. `docs` runs the checks too; when they fail, they run once more on the code from
before the run. If they were red already, documentation cannot repair them: no repair rounds,
and no `tests` in the `proof`.

### What failed before (phase 17)
- While the planner (or the worker that writes a reproduction) is busy, the checks also run on
  the code from before the run, in a clean worktree. The worker is told what failed there.
- A test that fails now for the same reason as then costs no repair round and does not fail
  the run. The reason is the trace without addresses, durations and folders. If the trace
  changed, the change reaches the code under test, so the worker has to go on: that is how a
  task whose failing test already exists still ends with a green one. So does a failure of a
  test, class or file that the task names, and of the locked reproduction.
- Such a run proves nothing by its tests: the suite is red. The level is `review` or `none`,
  the note names the tests, and the critic is asked whether the task requires one to pass.
- Only pytest that came to its end tells which tests failed. A red check of any other tool is
  the worker's to repair, as before; it sees the end of the log from before the run.
- A reproduction has to fail itself: the locked files run alone, and a test in them that
  failed all along does not count. Before, any red test in the suite would do.

### An unstable test
If pytest reports failed tests, these run once more alone. If they pass, everything runs once
more, and only that complete green run counts: a test that breaks after others passes alone
too. The notes name the tests that needed it.

### When the critic is asked
With `critic = "always"`, only about a version whose checks are green: a red one is repaired
first, or the run fails. Findings of an earlier version stay in the repair prompt until a
critic has seen the next green one. `on-failure` still asks about a red version.

### A failed agent (phase 17)
A limit, a missing login, a crash or a hang of one agent does not end the run. A passing error
(a crash, a malformed answer) gets one more try. Then the step goes, once, to another agent:
never on the same quota pool, and from another vendor if there is one. It keeps the role.
- The critic is always of another vendor than the worker that finished. If the new worker
  needs another critic and there is none, the worker is not replaced and the run stops.
- A race and the escalation ladder choose their workers themselves, so there only the planner
  and the scout are replaced. `handoff = false` does the same for a single run.
- What a worker left half done in the step where it failed is undone before the next one starts;
  the log names the git tree that keeps it. Otherwise the new worker would answer for it, and a
  critic of the first one's vendor could review it. The commit names both workers.
- An agent that failed in a role does not get it back, so the number of calls has a limit.
- `--resume` asks the router again: an agent whose pool is closed by now is replaced, or the run
  waits.

### The project profile (phase 17)
A worktree has only what git records. `[projects."<folder>"]` in the user's file says what else
the checks need: `commands` (each with a folder of its own), `setup` (`npm ci`), `copy`
(`.env`) and `protect` (files that only an npm script or a Makefile names).
- Every worktree gets it, the clean ones too, so a second run is a fair comparison.
- The setup runs before the first agent is asked: a wrong profile costs no quota. (A race or the
  ladder has asked its shared planner by then; only the list of files is checked before.) It may
  not change what git records, and what it did change is undone. It runs again when the change
  touches what it installs from; if it fails then, the change is red.
- Copied files are never part of a diff or a commit, whatever becomes of `.gitignore`. The
  agents can read them.
- A repository cannot bring such a table: it would choose commands and have files copied.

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

### `none` and `tests-changed` are not failures
The run stays `done`, exit code 0, and its branch is committed: a project without tests and
a user without a second vendor must still be able to work. What changes is what is claimed:
- the CLI, `--json`, the history, the commit message and the window all show the level;
- `application.branches.merge` refuses both unless the caller passes `accept_unproven`,
  and the window asks for that in a second question of its own;
- a run with no record (made before this ADR) is treated like `none`: fail closed;
- a lone finisher of a race without tests wins by `walkover`.

### A merge is a new result (phase 18)
A proof is about one commit on the code where the run started. Merged into a branch that has
moved on, or together with another run, the code is one that nobody has checked. `orchestra
merge` (`application/mergequeue.py`) therefore checks the merged code:
- The merge commits are made in git's object store (`git merge-tree`, git 2.38+), so nothing in
  the person's checkout changes and no hook runs. The checks run in a clean worktree with the
  project's profile, also if a run checked this exact code: its commands or setup may have been
  others. If a check or the setup rewrites files of the project, the result is not proven.
- If the merged change edits older tests or runner settings, the original ones run on the merged
  code too: a test that one run weakened, harmlessly for itself, may be the one that would catch
  the next. Without them passing the result is `tests-changed`, which nothing proves.
- The window's merge buttons use the same queue. `branches.merge`, which merges one run without
  these checks, is only a library function now.
- The runs go one after another. One that conflicts or fails the checks is left out, and the
  next goes on without it. Tests that fail in the same way without the run do not keep it out,
  but then nothing is proven.
- Unproven results (`none`, `tests-changed`, no test, red before) need a second yes; `--yes` alone
  does not cover them. The branch moves with `--ff-only` to the checked commit. If the branch,
  the checkout or a run changed meanwhile, nothing happens. The same if the merge would replace a
  file of the person that git ignores.

### The passport (phase 18)
`orchestra report` shows the record of a run. For that a run stores a short form of its evidence
(`evidence` in `run_meta`): commands, outcomes and names of failed tests, findings, notes; never
the output of the tests. An older run shows its level and says that no details were kept.

## Consequences
- `verification.passed` in `run --json` is now false when no test ran. The new
  `verification.outcome` (`passed`, `failed`, `no-tests`) tells the cases apart.
- Scripts that need tested work should check `proof`, not only the exit code.

## Limits
- `tests` means "the tests that exist passed", not "the tests are good". Tests that the run
  adds are the agent's own: only the critic and a person judge them.
- A helper outside the test folders that old tests import is code too, unless a check names it.
  So is a script or a settings file that only an npm script or a Makefile names
  (`"test": "node tools/run.js"`), unless the project profile lists it under `protect`.
- A new dependency is not put back, because new code often needs it. It could bring a plugin
  that changes the checks: the critic and a person see it in the diff.
- Outside pytest, the step that proves a reproduction sees that the checks fail, not which test
  failed. Where they were red already, the new test may reproduce nothing.
- With ten or more failures after the change pytest stops early, so what failed before the run
  cannot be told apart and the worker has to repair it all.
- A test that failed before for the same reason, although the task is about it, does not stop
  the run if the task does not name it. The level says that no test backs the result.
- Unit tests inside a source file (Rust, doctests, in-source Vitest) are code by path, so an edit
  of them starts no second run. Neither does a new test file that patches the code for others.
- An old build file (`pom.xml`, Gradle, `*.csproj`) may not build the new code, for example
  after a new dependency. An honest change then gets `tests-changed` and a person has to look.
- Without a project profile the clean worktree has no `node_modules` or `.env`, so where the
  checks need them, the tests do not count if an agent installed them, and an edit of an old
  test gives `tests-changed` even if the originals would pass.
- What a setup installs lies outside git, so green checks run once more in a clean worktree with
  a setup of its own. That costs time, not quota.
- A file copied by the profile can be read only by its owner on Linux and macOS. On Windows it
  inherits the rights of the state folder.
- `orchestra merge` runs neither `pre-merge-commit` nor `commit-msg` hooks: the commits are made
  outside the checkout. `post-merge` runs as usual.
- A part of a monorepo that is installed from the user's checkout (`pip install -e`) is tested
  as it is there, unless it lies in the folder of the check or in its `src`.
- A file that the code needs, git ignores and only the checks themselves write goes unnoticed.
- If a code change makes only some of the tests skip, nothing notices.
- Code can ask whether it is being tested (an environment variable, `sys.modules`) and answer
  differently, and code in the test process can reach whatever that process can. No run of the
  tests shows that; the critic and a person read the code.
- A new top-level module with the name of a standard one (`sched.py`) counts as an edit of the
  runner. If the code needs it, an honest change gets `tests-changed`.
- Exit code 0 of any other tool (a custom command, `npm test`, `dotnet test`, Gradle)
  is trusted, even if it ran zero tests.
- After a handoff, or when a worker fails in a repair round, the critic may come from the vendor of
  an earlier worker (ADR 0007), so it may see some of its own vendor's lines. That happens only if
  no third vendor is available.
- Pools are checked when a run starts, is resumed or changes an agent, not before every call: a run
  can go over your reserve by what its own agents use.
