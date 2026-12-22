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
- **`orchestra mcp`** (ADR 0014) speaks MCP over stdio only: the client starts it, it has
  no port and ends with the client's session. Its tools never edit files, commit or merge;
  agents run read-only, in the folder the client started it in or in a `cwd` that must be
  an existing folder. Agent text reaches the caller without escape or control characters,
  and every agent-starting tool refuses to run inside an agent that ai-orchestra launched,
  by `ORCHESTRA_DEPTH` and, since a client may filter the environment of its servers, by
  its own parent processes (one owning a running run means it was launched by us).
- The **plugin** (`plugin/`) is instructions only — no hooks, MCP servers or code — and
  acts solely by calling the local `orchestra` CLI under the host's own permissions.
- Writing runs happen in a **separate git worktree** on a fresh branch; your working tree
  and branches are never modified; only the controller commits. The one exception is the
  window's "Merge branch", which you confirm: it merges only into the branch you agreed to,
  only with a clean checkout, undoes a conflict and never pushes.
- **A guard before the commit** (`guard.py`): new secrets, changes to CI, git hooks and agent
  or editor settings, and invisible characters are committed only after a person's yes. It
  finds accidents and simple tricks, not every leak: secrets are known token formats and
  random text assigned to a key-like name, files over 5 MB are not read and
  need the same yes, and scripts in `package.json` or build files count as code.
- **The test that reproduces a bug is locked** in `fix` mode, and `test` and `docs` modes need a
  person's yes for any other file. Older tests and test settings are not locked yet: read
  such changes in the diff.
- **New secrets are not sent to a critic** (another vendor) without a person's yes, in `run`
  and in `orchestra review`. This covers what the change adds: agents can still read every
  file in the project folder, ignored ones such as `.env` included.
- The controller runs git in the worktree with **every hook off**: a relative
  `core.hooksPath` names files the agent can write.
- The **window** (`orchestra app`, ADR 0013) opens no port and starts no server. Its page
  may run only its own script (CSP by hash, no network) and shows agent text only as
  plain text, so a crafted answer cannot call the Python bridge.

## Accepted risk: verification runs agent-written code on your machine
`orchestra run` executes your test commands against code an agent just wrote — that is
what "tests decide" means. Mitigations: an isolated worktree, an environment without
credentials, wall-clock and idle timeouts with whole-process-tree kill, programs resolved
from `PATH` only (never from the repository), and `--confirm`, which asks before every
edit, before running verification and before the commit. There is no OS sandbox for the
test run itself; use `--confirm` or a disposable VM/container for untrusted repositories.

## Accepted risk: the benchmark runs agent-written code too
`orchestra bench` judges each result by running hidden tests against the code an agent just
wrote, with the same mitigations as `run` (temp repositories, no credentials, timeouts,
process-tree kill). The judge cannot be fooled by files the agent planted: it runs from its
own folder under `python -I`, with an empty pytest config and no conftest. Aider Polyglot
exercises are downloaded from GitHub at a pinned commit; their tests run on your machine.

## Reporting
Please open a private security advisory on the GitHub repository.
