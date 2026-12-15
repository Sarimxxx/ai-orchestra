# ADR 0009 — Benchmark: orchestrator vs single agents, judged by hidden tests

- Status: accepted (2026-12-14)

## Context
The claim worth testing is that the orchestrator (plan → one worker → tests → blind critic
from another vendor → repairs) solves more tasks than one agent alone, and what that costs in
subscription quota. Public suites that need Docker (SWE-bench, Terminal-Bench) are out of
scope for a Windows-native tool. LiveCodeBench is single-function competitive programming,
where planning and review add little, and its dataset is large. It was left out (owner's
decision, 2026-12-14).

## Decision
- **Suites.** (1) Ten own multi-file Python tasks shipped in `src/orchestra/bench/suite`:
  five bug fixes (`mode = "fix"`) and five features (`mode = "auto"`), each with hidden tests
  and a reference solution. (2) Aider Polyglot, Python track (34 Exercism exercises, MIT),
  downloaded on first use and pinned to commit `7e0611e`. Nothing from it is vendored.
- **Validity.** `orchestra bench --self-check` (CI runs it for the own suite on Windows and
  Ubuntu) proves each task fails as given and passes with its reference solution: neither
  trivial nor impossible. Writing it caught a wrong expected value in one of our own tests.
- **Arms.** `orchestra` (the full `run` workflow in the task's mode) versus `solo:<role>`.
  Solo arms get the orchestrator's own implementer prompt and the same single nudge when they
  change nothing, so the comparison measures the workflow, not prompt wording. (A first live
  smoke without that parity showed solo Codex "succeeding" without editing a file.) Default
  arms: orchestra, solo Codex, solo Antigravity, solo Claude on `sonnet@low` to spare the Pro
  window (owner's choice; reported under that name, not as "best Claude").
- **Judging.** After the agent finishes, the controller runs the hidden tests from its own
  temp folder with `python -I` and an empty pytest config, no conftest, and the real pytest
  imported before the agent's code is on the path. The agent's own config, conftest,
  planted `pytest.py` or symlinks cannot change the verdict.
- **Metrics.** Solve rate with a 95% Wilson interval; median and p90 wall time; patch size
  (lines added + deleted); share of each pool's 5-hour window spent per solved task, from
  zero-cost quota reads before and after each pair.
- **Scenarios.** `full`, and `deficit-<provider>` (`--exhausted claude-code`): the provider
  is removed from every arm, which simulates a spent pool. It is a simulation, not a real
  exhausted window.
- **Quota safety.** Pairs run one at a time. The first quota, login or disabled-provider
  error pauses the session (exit 3) and is not counted. Re-running the same command resumes,
  so a `--full` run can be spread over several windows (ADR 0002).
- **Order.** Task by task; the arm that goes first rotates, so no arm always runs on a fresh
  window.

## Consequences
- Ten tasks give wide intervals (about ±30 points). A smoke run checks that everything works;
  it cannot rank arms. Rankings need `--full` (44 tasks), and still k = 1.
- Aider exercises are public and probably in the models' training data. The own tasks are
  new, but small.
- Quota shares are approximate: Antigravity's 5-hour window slides, Claude's quota is only
  observed during its own runs, and percentages are coarse.
- The orchestrator spends more per attempt by design (planner, worker, critic). The useful
  number is quota per solved task.
