# ADR 0010 — Hard suite, defect-only calibration, paired statistics

- Status: accepted (2026-12-15)
- Extends: [ADR 0009](0009-benchmark-method.md)

## Context
The smoke run (README, 2026-12-14/15) could not rank anything: almost every arm solved almost
every task. The own tasks are about 140 lines each and their prompts list every requirement
the hidden tests check, so nothing is left for planning, tests-first or a cross-vendor critic
to catch. Comparing two solve rates with Wilson intervals also wastes the fact that every arm
runs the same tasks.

## Decision
- **Hard suite.** A third source, `hard`, in `src/orchestra/bench/suite/hard/<name>/` with the
  same layout as the own tasks (`task.toml`, `repo/`, `hidden/`, `solution/`). Ids are
  `hard/<name>`; `--suite hard` selects them and `all` includes them. Ten tasks, five
  fixes and five features (2026-12-15). Each task:
  - starts from a small but real project: three to five modules (about 100-270 lines of
    code), a README that states the rules, and its own tests that pass as given. The
    difficulty is in rules that are written down but easy to miss, and in the same rule
    applying in several places, not in size;
  - needs a change in at least two files;
  - is written like an issue (goal and context), not a checklist of what the tests assert;
  - is **fair**: every hidden assertion follows from a sentence of the prompt or from the
    repository (docstrings, README, existing tests, the behaviour of code it must stay
    consistent with). No hidden trivia.
- **Calibration fixes defects only.** Before the measured run, one pilot pass of `solo:codex`
  (k = 1) on the hard suite. Pilot results are discarded, never reported as results. A task
  is edited or dropped only for a *defect* found by reading the failure: an ambiguous prompt
  with a second reasonable reading that the tests reject, an assertion that does not follow
  from the prompt or the repository, or a flaky test. A task is **never** dropped or changed
  because an arm solved it or failed it: selecting on one arm's outcome biases the later
  comparison against that arm (regression to the mean). Every change is listed in the
  results section with its reason.
- **Paired comparison is the primary metric.** For the orchestrator against each solo arm,
  on the tasks both finished (errors excluded): per task, each arm's solve fraction over its
  runs; `wins` = tasks where the orchestrator's fraction is higher, `losses` = lower. The
  p-value is the exact two-sided sign test on wins vs losses (with k = 1 this is the exact
  McNemar test). Ties carry no information and are reported, not tested. Wilson intervals
  and quota per solved task stay as secondary metrics.
- **Repeats.** `--k N` runs every pair N times (`rep` 0..N-1, stored in each result; old
  results count as `rep` 0). Default 1.
- **Pre-registered hypothesis.** On the hard suite the orchestrator solves more tasks than
  solo Codex (the vendor of its default worker), at a two-sided α = 0.05. The other solo arms
  are reported the same way, as secondary comparisons. Solo Claude (`sonnet@low`) runs on the
  hard suite only, to protect the Pro window.

## Consequences
- With ten tasks the test has little power: if the orchestrator never loses, it needs
  6 or more wins for p < 0.05 (2 × 0.5⁶ ≈ 0.031; five wins give 0.0625). A null result is
  likely and will be reported as such, with the counts.
- The author of the tasks also wrote the orchestrator. The fairness rule, the defect-only
  calibration and publishing every task with its reference solution are the guards; they
  do not remove the bias completely.
- Repeats with k > 1 are not independent samples of new tasks; they only reduce the noise of
  each per-task fraction.
