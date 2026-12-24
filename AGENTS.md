# Notes for AI agents (Codex, Antigravity and others)

Read [CLAUDE.md](CLAUDE.md) first: its commands, invariants and engineering rules apply to
every agent. [ADR 0015](docs/adr/0015-what-counts-as-proof.md) says what counts as proof.

- Work only in the checkout or worktree you were started in, and change only the files the
  task names.
- Never weaken, skip or delete a test to make it pass, and never edit a runner's settings for that.
- Do not push, merge, rewrite history or change remotes and git config.
- Do not start the real `claude`, `codex` or `agy` from code or tests: `tests/helpers/fake_cli.py`
  stands in for them.
- Report what you ran and its real output. "Not checked" is a good answer, a guess is not.
