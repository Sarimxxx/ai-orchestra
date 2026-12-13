# ADR 0006 — Deterministic, explainable, quota-aware router; everything configurable

- Status: accepted (2026-12-13)

## Context
The user owns three subscriptions with separate quota pools of unknown absolute size.
The goal is to use all of them to the maximum without paid overflow and without starving
the user's own Claude work (the conductor session shares Claude's pool). Existing tools
either only display quota or let an LLM "boss" pick by prompt (non-deterministic).

## Decision
- A **deterministic Python router** ranks candidates `provider:model@effort` per role and
  tier; `orchestra route` prints the full ranking with reasons and exclusions.
- **Pool states** from live quota (`burn` / `normal` / `save` / `blocked` / `unknown`):
  block at 95%, Claude reserve (default 40% of its 5-hour window), *burn* when a weekly
  window resets within 36 h with quota left, *save* when spending outpaces time. Cached
  windows whose reset passed count as empty.
- **Costs**: relative priors per model (vendor rate cards; Claude ×1.8 headless factor
  from community measurements) are replaced by **measured** quota deltas (EWMA, ≥ 3
  samples) taken with zero-cost reads before/after each routed run.
- **Failover**: on quota/auth/invalid-output the task is retried once on the next-best
  *other* pool; then it stops with the earliest reset time (no paid overflow, ADR 0002).
- **Everything is configuration**: roles (`planner/worker/critic/scout/synthesizer`, each
  `auto` or fixed), tier tables, strategies (`balanced/quality/economy/speed/burn`),
  thresholds, weights, profiles (built-in and user), with provenance shown by
  `orchestra config --sources`. Precedence: flag > project (safe keys) > profile > user >
  defaults. The cross-vendor critic rule (ADR 0004) cannot be configured away.

## Consequences
- Decisions are reproducible and testable without models; the user can always see why.
- Priors are rough by design; quality improves as measurements accumulate.
