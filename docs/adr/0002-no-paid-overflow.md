# ADR 0002 — No paid overflow

- Status: accepted (2026-12-13); amended by [ADR 0011](0011-own-logins-free-paid-local-keys.md)
  and by the addendum below (2026-12-17)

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

## Addendum (2026-12-17): paid usage is a per-vendor opt-in, off by default

Other people want to let a CLI spend paid credits; the owner decided that this is the
user's choice per vendor, never the default (audit G2, G9).

- `[providers.<name>] allow_paid = false` by default, user file only. While it is off:
  - a pool whose CLI reports that the account *can* overflow into paid credits is
    blocked (Codex `credits.hasCredits`, Antigravity `/credits` with a balance; an
    unreadable credit report counts as "can", so the check fails closed);
  - an exhausted pool is parked until its reset, as before.
- With `allow_paid = true` an exhausted pool stays usable (state `save`, ranked low) and
  the CLI's own paid overflow takes over. The user's `budget` and reserves still block:
  paid usage never tops them up. Models in `blocked_models` stay blocked.
- Copilot reports neither quota nor paid usage. `max_ai_credits` (user file only) passes
  `--max-ai-credits` to every task as a hard ceiling; it counts all AI credits, the
  plan's included ones too, so it is off unless the user sets it.
- `routing.codex_reserve = 0.40` keeps part of Codex for the user's own ChatGPT work, as
  `claude_reserve` does for Claude (audit G1). Both reserves and `routing.block_at` are
  user file only now, so a repository cannot lower them or push pools to exhaustion; the
  user's `budget` is checked on its own, so no `block_at` value can lift it.

## Addendum (2026-12-23) — unavailable quota

- A failed probe affects only its provider. Retry once, then use the latest stored
  observation per pool if its age is between zero and 15 minutes inclusive. Keep the
  paid-credit warnings with it.
- When a CLI that reports its quota on demand (Codex, Antigravity) still has no usable
  observation, block its missing pools while `allow_paid` is off. This includes both
  Antigravity groups.
- Claude is not blocked that way. Its usage file is as old as the last look at the status
  line, so a file that is older than 15 minutes, or has a window that was reset, is only
  no live value. Then the last stored observation counts, whatever its age: use only grows
  until the window resets. Without any, the state stays unknown, as before.
- A sign of paid credits counts even when the windows cannot be read, and paid usage does not lift
  the reserve. An agent that you name yourself (`--provider`, `--members`, `--critics`) runs even if
  its pool is closed: that is your decision, and the CLI may spend credits then.
- Windows are optional. Apply limits to the windows actually reported. No usable
  window means the probe failed. A failed probe gives no evidence of a reset.
- One CLI command shares a quota read across its routing decisions for 15 minutes, or until
  an agent of that provider hits its limit. A new observation
  can measure the previous task without an extra usage command. Skip ambiguous
  intervals, including overlapping runs and mixed models in one pool. Estimates for
  writing runs use run samples. Historical samples from routed asks stay with asks.
