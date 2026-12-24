# ADR 0011 — Own logins: paid, free, local, and keys kept inside the CLI

- Status: accepted (2026-12-16)
- Amends: [ADR 0001](0001-subscription-only.md), [ADR 0002](0002-no-paid-overflow.md)

## Context
ADR 0001 allowed exactly one kind of login: a paid consumer subscription. The v1.0 plan
adds agents that cost nothing: Codex on ChatGPT Free, Antigravity on a free Google
account, GitHub Copilot CLI, OpenCode with a local Ollama model or a free-tier API key
(OpenRouter `:free`, Groq, Gemini API free). A free pool used first spares
the paid subscriptions, but the router could not tell the pools apart.

What the CLIs report (checked live on 2026-12-16):

| CLI | Plan source | Example |
|---|---|---|
| `claude auth status` | `subscriptionType` | `pro` |
| `codex` app-server `account/rateLimits/read` | `rateLimits.planType` | `team` (Business) |
| `agy login --status`, `agy usage --json` | none | — |

## Decision
- **Four plan kinds** (`PlanKind`): `free`, `paid`, `local`, `key`. `AuthStatus` carries
  `plan` (or `None` when unknown) and the vendor's `plan_name`. Only the name `free`
  maps to `free`; every other reported name is `paid`, because a wrong "paid" only
  loses a bonus while a wrong "free" would spend a subscription first.
- **Configured plan wins.** `[providers.<name>] plan = "…"` in the *user* file overrides
  detection (Antigravity reports nothing). A project file may not set it: a cloned
  repository must not describe the user's account.
- **`free-first` strategy.** Free pools +4, local +2 (above the whole preference spread
  of a tier and the burn bonus), then scored as `balanced`. Blocked pools stay excluded:
  an exhausted free pool parks or fails over, it is never topped up with paid usage.
  Plans are detected (zero-cost status calls) only when this strategy is active.
- **Keys stay inside the CLI.** A `key` login is allowed only for providers built for it
  (OpenCode, phase B), and only when the key lives in that CLI's own store. ai-orchestra
  never reads, stores or passes a key: `core/env.py` still strips `*_API_KEY` and every
  other credential variable. `claude --bare`, `codex --oss` and API-key logins of the
  three subscription CLIs remain forbidden; `doctor` still fails them.
- **No paid overflow still holds.** A free-tier key must have billing disabled; models
  outside the free tier are blocked by `blocked_models` and an allowlist (phase B).

## Consequences
- `orchestra doctor` shows each plan (`plan pro → paid`, `plan unknown`, `plan free (from
  config)`); `orchestra route --strategy free-first` shows `plan …` and the bonus.
- Plan names are vendor strings that may change; an unknown one degrades to `paid`.
- Codex `auth_status` now also starts the app-server once (about a second).

## Addendum (phase B.1, 2026-12-16)
- **Pool budget.** `[providers.<name>] budget` (user file only) is the share of every
  quota window ai-orchestra may use; beyond it the pool is blocked like an exhausted one.
  With Claude's `claude_reserve` the stricter limit wins.
- **Any window blocks.** Windows of other lengths (`other`) block a pool too, so an
  unfamiliar free-plan limit cannot be overrun.
- **Backend refusal wins.** Codex `ordinaryUsageAllowed: false` or a
  `rateLimitReachedType` marks every window full, whatever the percentages say.
- **Parking.** When every candidate is blocked, the error names each pool's reset time and
  says to retry after it; nothing is topped up with paid usage.
- **Credits.** `doctor` reads Antigravity's Google AI credits (`agy -p "/credits"`, a
  zero-cost report) and warns when a balance could pay for overflow, like Codex credits.
- Free-plan behaviour is tested on synthetic fixtures (`*.synthetic.json`) built from the
  verified schemas; a live free-account run is left for phase H (one account per vendor).
- **GitHub Models removed (phase 17.8, 2026-12-23).** GitHub Models is shut down and is
  not an OpenCode 1.19.6 provider (`providers/opencode.py`), so it is no longer listed as
  a working option.

## Addendum (phase 18.1, 2026-12-23) — free agents as workers

- Providers opt into workspace writing. Routing checks this capability and the
  model policy for workers and other write requests. Copilot and OpenCode
  support explicit selection. A check result does not change configuration.
- Only file operations in the worktree are intended. The controller owns tests.
  The write probe checks both create and edit and looks for outside, shell and
  repository hook markers. A failure rules out using the CLI as a worker.
  An inconclusive result gives no evidence of isolation.
- For CLIs without native schema enforcement the schema travels in the prompt
  on stdin. Python validation remains mandatory (ADR 0005). One correction
  is allowed for malformed output, including any retry owned by the run engine.
- Existing billing, credential and critic rules remain in force. OpenCode's
  backends share one vendor for review. Copilot's vendor is GitHub. Neither
  identifies the actual model developer. Local models cannot be critics.
- Checked live on 2026-12-23: Copilot 1.0.127 and OpenCode 1.19.6 V1 pass the write canary.
  They stay out of the default tiers all the same: routing there by default would send code
  to two more companies without the user's decision. For the same reason a project file cannot
  name them, or switch on a provider that the user switched off, unless the user config does.
- A repository can bring code that OpenCode 1.19.6 runs at startup, whatever its flags say.
  A project with OpenCode settings is therefore refused, for reading as well. See
  [provider policies and limits](../providers.md#free-workers-and-structured-answers-phase-181).
