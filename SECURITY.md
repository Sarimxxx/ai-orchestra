# Security model

ai-orchestra drives AI agents that read and change code. These are its trust boundaries.

## What is trusted
- **You and your user config** (`%APPDATA%\ai-orchestra\config.toml` /
  `$XDG_CONFIG_HOME/ai-orchestra/config.toml`) and command-line flags.
- The **official, unmodified CLIs** (`claude`, `codex`, `agy`) and their own logins.

## What is not trusted
- **The repository you run in.** Its `.orchestra.toml` may tune behaviour (timeouts,
  roles, strategy) but can never set: executables, `blocked_models`, `state_dir`,
  `profile`/`profiles`, `modes`, `verify` or `providers.manual` — so it cannot choose what
  runs, unlock paid models, turn off isolation or the critic, or make runs wait for a
  person. Claude Code runs never load the repository's
  `.claude/settings*.json` hooks. A git-tracked `.venv` interpreter is never executed.
- **Agent output.** Every reply is schema-validated; untrusted text (diffs, logs, other
  agents' answers) is fenced as data with random boundaries; invisible/bidi characters are
  stripped. Claims are ignored: diffs and test results decide.

## Isolation
- Child processes get an allowlisted environment: no API keys, tokens or session
  variables (see ADR 0001). Only native executables are launched; prompts go via stdin.
- Read-only roles are enforced per CLI and verified by `orchestra doctor --deep` (create,
  edit, shell and repository-hook escapes all checked).
- **No nesting:** every child gets `ORCHESTRA_DEPTH` = parent + 1; an agent launched by
  ai-orchestra cannot start `ask`, `council`, `review`, `run` or `doctor --deep` through
  an installed plugin (ADR 0008).
- The **plugin** (`plugin/`) is instructions only — no hooks, MCP servers or code — and
  acts solely by calling the local `orchestra` CLI under the host's own permissions.
- Writing runs happen in a **separate git worktree** on a fresh branch; your working tree
  and branches are never modified; only the controller commits.

## Accepted risk: verification runs agent-written code on your machine
`orchestra run` executes your test commands against code an agent just wrote — that is
what "tests decide" means. Mitigations: an isolated worktree, an environment without
credentials, wall-clock and idle timeouts with whole-process-tree kill, programs resolved
from `PATH` only (never from the repository), and `--confirm`, which asks before every
edit, before running verification and before the commit. There is no OS sandbox for the
test run itself; use `--confirm` or a disposable VM/container for untrusted repositories.

## Reporting
Please open a private security advisory on the GitHub repository.
