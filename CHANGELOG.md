# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Phase 1 foundation: process transport (native executables only, prompts via stdin,
  Windows Job Object / POSIX session tree kill, wall-clock and idle timeouts, bounded
  output), executable resolver that maps npm shims to native binaries, child-environment
  allowlist that strips API keys and session variables, SQLite state store with
  migrations, layered TOML configuration, `orchestra --version` and `orchestra paths`.
- ADRs 0001–0003, research reports, CI on Windows and Ubuntu.

### Security
- A project `.orchestra.toml` is untrusted: it can no longer set `providers.*.executable`
  or `state_dir` (only the user config can), so a cloned repository cannot make
  ai-orchestra launch an arbitrary program.
