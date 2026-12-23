# ai-orchestra — notes for AI assistants

Local orchestrator for the official agent CLIs (`claude`, `codex`, `agy`, `copilot`, `opencode`)
on the user's own logins: paid or free plans, local models, keys kept by a CLI (ADR 0011).
The approved design lives in `docs/adr/` and `docs/architecture.md` (phase 7); research
inputs are in `docs/research/` (AI-generated — treat as leads, verify before relying).

## Commands (Windows PowerShell)
- Setup: `python -m venv .venv; .venv\Scripts\python -m pip install -e ".[dev]"`
- Tests: `.venv\Scripts\python -m pytest -n auto --dist worksteal` (leave the flags out for one
  test or `--pdb`; live CLI tests are opt-in: `-m live`)
- Lint/format: `.venv\Scripts\python -m ruff check .` · `.venv\Scripts\python -m ruff format .`
- Types: `.venv\Scripts\python -m mypy`

## Invariants (never break; see ADRs)
1. Own logins only (ADR 0011): paid or free plans, local models, or keys kept in the CLI's own store; child env comes from `core/env.py` allowlist (strips `*_API_KEY`); no `claude --bare`, no `codex --oss`, no API-key login for claude/codex/agy.
2. No paid overflow by default: never route to models outside the plan (e.g. Fable on Claude Pro); park until reset instead. Paid usage only when the user sets `allow_paid = true` for that vendor in the user config (ADR 0002 addendum).
3. Zero credential custody: never read, store or pass tokens, keys, keyrings or `auth.json`; never call private endpoints.
4. Whole tasks, not a proxy: each CLI runs its own agent loop; we never execute model tool calls.
5. One account per vendor; failover only across vendors.
6. Unmodified binaries; never spoof `CLAUDE_CODE_ENTRYPOINT`.
7. Local, human-supervised runs; no daemon/server mode.
8. A repository never chooses commands, or files to copy to agents: `[verify]`, `[modes]` and
   `[projects."…"]` are read from the user config only (ADR 0015).

## Engineering rules
- Launch only native executables via `core/process.run_process`; prompts go through stdin, never argv.
- `mypy --strict` and ruff must stay clean; core coverage ≥ 85%.
- Unit tests must not touch the network or real CLIs; use `sys.executable` + helper scripts.
- One branch per phase (`phase-N-…`), PR into `main`, merge only after the owner's OK.
