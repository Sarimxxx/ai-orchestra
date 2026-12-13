# ADR 0003 — Native executables, prompts over stdin, whole-tree supervision

- Status: accepted (2026-12-13)

## Context
On Windows `claude` and `codex` are usually installed by npm, which puts `.cmd` shims on
`PATH`. `CreateProcess` runs `.cmd`/`.bat` files through `cmd.exe` even with
`shell=False`, which re-parses arguments (the "BatBadBut" class, CVE-2024-24576) and caps
the command line at 8191 characters. Killing a shim on timeout leaves its Node/native
child running and burning quota. `agy -p` hangs if stdin is left open.

## Decision
- `orchestra.core.resolve` maps npm shims to the native binaries shipped inside the
  packages (`@anthropic-ai/claude-code/bin/claude.exe`,
  `@openai/codex-win32-*/vendor/*/bin/codex.exe`); `agy` is already native.
- `orchestra.core.process.validate_argv` refuses anything but an absolute path to an
  existing `.exe` on Windows.
- Prompts and any untrusted text go through **stdin as UTF-8 bytes**; stdin is closed
  right after writing, or is the null device when there is nothing to send.
- Each child starts suspended, is assigned to an anonymous **Job Object** with
  `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, then resumed; on POSIX it gets its own session.
  Timeouts (wall-clock and idle) terminate the whole tree.
- stdout and stderr are drained concurrently into bounded buffers.
- Executable overrides (`providers.*.executable`) and `state_dir` are accepted only from
  the user config file. A project `.orchestra.toml` arrives with any cloned repository and
  is untrusted, so those keys there are a configuration error.

## Consequences
- No argument injection and no command-line length limit for prompts.
- Leftover grandchildren are killed even after a normal exit.
- The resolver must learn new package layouts when vendors change them; contract tests
  in phase 2 catch that.
