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

## Amendment (2026-12-15, after the pilot, before any other arm ran)
- **Pilot result.** `solo:codex` (`gpt-6.2-sol@medium`, k = 1) solved 10/10 hard tasks
  (median 168 s, about 0.7% of the Codex 5-hour window per task). Reading the runs found no
  defect, so no task was changed. Against solo Codex the orchestrator can only tie on this
  suite, so the original hypothesis cannot be tested here; that is reported as a finding.
- **New primary hypothesis**, fixed before any Antigravity or orchestrator run on the hard
  suite: the verify-first workflow lifts a weaker worker. `orchestra:antigravity` (the
  orchestrator with its worker pinned to Antigravity `gemini-4-neon-medium`; planner and
  critic chosen by the router, the critic always from another vendor) solves more hard
  tasks than `solo:antigravity`, exact two-sided sign test, α = 0.05, k = 1.
- **Why this comparison.** It was chosen because Codex hit the ceiling, not because of any
  Antigravity result: none existed on the hard suite when this was written. The worker is
  the same model in both arms, so a difference measures the workflow (plan, tests first,
  cross-vendor critic, repairs), not a stronger model. The planner and critic may be
  stronger models; that is part of the workflow being measured and is reported per run.
- **Arms of the measured run:** `orchestra:antigravity`, `solo:antigravity`. The pilot's
  `solo:codex` results are not mixed into it.
- **Bench support:** an arm `orchestra:<role>` pins the orchestrator's worker; its name in
  the results carries the role, and the paired table compares every orchestrator arm with
  every solo arm.
- **Restart after a harness defect (2026-12-15).** The first measured run was stopped after
  two pairs (`hard/acl-rules`: orchestrator failed, solo solved). The orchestrator's repro
  step had failed on "agy stopped after denied actions: command": on Windows agy cannot
  run shell commands under `--sandbox`, and when it then returns an empty response the
  provider treated the whole step as failed, without letting tests check the edits on
  disk. The orchestrator calls agy more often than the solo arm, so this biased the
  comparison. Fix: for writers a denial is only a warning (see `docs/providers.md`); it is
  the same for both arms. Both recorded pairs were discarded and the run restarted from
  zero. The hypothesis, arms, test and α are unchanged; no task was changed.
- **Result (2026-12-15).** `orchestra:antigravity` 9/10, `solo:antigravity` 9/10: 0 wins,
  0 losses, 10 ties, exact sign test p = 1.0. The hypothesis is **not supported**. Both
  arms missed `event-replay`: the orchestrator's worker wrote no repro test even after the
  nudge, and solo got a Gemini `404 NOT_FOUND` on its first call (counted as a failure, as
  the rules fixed beforehand say; excluding that pair changes nothing). The orchestrator
  took about 2.5x the time (median 550 s vs 223 s) and over twice the Gemini quota per
  solved task (3.9% vs 1.7%), plus 1.1% of Codex. On tasks a solo agent can already solve,
  the workflow's value has to come from elsewhere (deficit scenarios, harder tasks).
