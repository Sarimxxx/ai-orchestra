# ADR 0002 — No paid overflow

- Status: accepted (2026-12-13); amended by [ADR 0011](0011-own-logins-free-paid-local-keys.md)

## Context
Every vendor offers a way to keep working after the included allowance runs out, and
each of them costs money: Claude usage credits (and Fable on Claude Pro bills them from
the first request), ChatGPT Business workspace credits, Google AI credits. None of the
vendors publishes absolute quota numbers; only live percentages are available.

## Decision
- Models outside the user's plan are excluded from routing (e.g. `fable` on Claude Pro).
- When a pool is exhausted, the router re-routes to another vendor's subscription or
  **parks** the task until the window's `resetsAt`; it never relies on overflow billing.
- `orchestra doctor` prints a checklist reminding the user to keep overage disabled in
  all three accounts (this cannot be verified programmatically without reading
  credentials, which ADR 0001 forbids).

## Consequences
- Long jobs may pause until a quota window resets. Throughput is traded for a hard
  guarantee of zero surprise bills.
