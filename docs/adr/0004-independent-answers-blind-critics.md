# ADR 0004 — Independent answers and blind cross-vendor critics

- Status: accepted (2026-12-13)

## Context
Multi-round debate between models drifts toward conformity and can turn right answers
into wrong ones (Wynn et al. 2025; "Debate or Vote" 2025). Independent answers plus one
judge give most of the gain at a fraction of the cost (RE-MAD). For code, an agentic
critic with repository access and execution evidence (tests, traces) beats a critic that
only sees the diff (SWE-Review, FALCON), and a model reviewing its own vendor's work
shares its blind spots.

## Decision
- **Council:** members answer the same question in parallel, never seeing each other.
  Answers are anonymized (A, B, C) before one synthesis; the human sees every answer.
  Zero debate rounds, no majority vote.
- **Review:** the critic receives the spec, the diff and the test log as fenced data,
  reads the repository read-only, and never sees the author's reasoning.
- **Hard rule:** a critic must come from a different vendor than the author
  (`roles.ensure_independent_critic`); no configuration can turn it off.
- Findings from several critics are merged by location; agreement is shown ("agreed by
  2"), not used as a vote.

## Consequences
- A council costs N+1 agent calls; reviews cost one call per critic.
- Teams with a single subscription can still use council (same vendor, different
  models) but not an independent review.
