# migrun

In-memory schema migration runner with canonical checksums, per-migration
transactional rollback, dirty-state protection, and reversible down migrations.

## Public API

Exported from `migrun`:

- Exceptions:
  - `MigrationError(ValueError)`
  - `ChecksumMismatchError(MigrationError)`
  - `MissingMigrationError(MigrationError)`
  - `OutOfOrderError(MigrationError)`
  - `IrreversibleMigrationError(MigrationError)`
  - `DirtyStateError(MigrationError)`
  - `MigrationExecutionError(MigrationError)`
- Types:
  - `Database` (in-memory database with `.data: dict[str, Any]`, `.snapshot() -> dict[str, Any]`, `.restore(snap)`).
  - `Migration(version: int, name: str, up: Callable[[Database], None], down: Callable[[Database], None] | None = None, sql_up: str = "", sql_down: str = "", transactional: bool = True)`.
  - `MigrationRecord(version: int, name: str, checksum: str, status: str)` (`status` is `"applied"` or `"dirty"`).
  - `MigrationRunner(db: Database, migrations: Sequence[Migration])`:
    - `verify() -> None`
    - `status() -> list[MigrationRecord]`
    - `up(target: int | None = None, *, allow_out_of_order: bool = False) -> list[int]`
    - `down(target: int | None = None, *, steps: int | None = None) -> list[int]`
    - `repair(version: int) -> None`

- Function: `canonical_checksum(sql: str) -> str` (rule 1).

The migration history lives inside the `Database`, so a new `MigrationRunner` on the
same `db` sees every record written by an earlier runner.

## Rules

1. **Canonical checksum.** Each migration's checksum is the SHA-256 hex digest of its normalized `sql_up`:
   - Convert `\r\n` and `\r` to `\n`.
   - Drop any line whose first non-whitespace characters are `--` (comment-only lines).
   - Strip trailing whitespace on every remaining line.
   - Strip leading and trailing blank lines.
   - Join with `\n` and hash as UTF-8.
   Thus CRLF vs LF, comment lines, trailing spaces, and leading/trailing blank lines produce the **same** checksum, while real SQL changes produce a different checksum.
2. **Duplicate or invalid versions.** Duplicate `version` numbers or `version <= 0` in `migrations` raise `MigrationError` at runner construction.
3. **Integrity checks before any run.** `verify()`, `up()`, and `down()` all perform these checks **before executing any migration**:
   - If any recorded migration has `status == "dirty"`, raise `DirtyStateError`.
   - If any applied version in history is missing from `migrations`, raise `MissingMigrationError`.
   - If any applied migration's current canonical checksum differs from the recorded checksum, raise `ChecksumMismatchError`.
4. **Out-of-order migrations.** During `up()`, if an unapplied migration to run has `version < max_applied_version`, raise `OutOfOrderError` unless `allow_out_of_order=True`.
5. **Running `up(target=None, allow_out_of_order=False)`.**
   - Selects unapplied migrations with `version <= target` (or all if `target is None`), sorted by `version asc`.
   - Runs each migration `m` sequentially.
   - If `m.transactional` is `True`: take `db.snapshot()` before running `m.up(db)`. If `m.up(db)` raises, call `db.restore(snap)`, do **not** mark `m` as applied (so earlier migrations `1..k-1` stay applied and fixing `m` allows resuming at `m`), and raise `MigrationExecutionError` (chaining the original exception).
   - If `m.transactional` is `False`: do **not** restore `db` on failure; record `m` with `status="dirty"` in history and raise `MigrationExecutionError`. Subsequent `up()`/`down()`/`verify()` calls raise `DirtyStateError` until `repair(m.version)` is called.
   - Returns the list of newly applied version numbers in execution order.
6. **Running `down(target=None, steps=None)`.**
   - Passing both `target` and `steps` raises `MigrationError`; `steps is not None and steps <= 0` raises `MigrationError`.
   - Selects applied migrations in **descending** version order:
     - If `steps is not None`: the highest `steps` applied migrations.
     - If `target is not None`: all applied migrations with `version > target`.
     - If both are `None`: all applied migrations.
   - **Pre-flight irreversibility check:** if **any** migration in the selected rollback batch has `down is None`, raise `IrreversibleMigrationError` **before rolling back any migration** (completely atomic).
   - Runs each `m.down(db)` in descending order. If `m.transactional` is `True` and `m.down(db)` raises, restore `db` to pre-`m` snapshot, leave `m` recorded as applied, and raise `MigrationExecutionError` (earlier successful rollbacks in the batch stay rolled back). If `m.transactional` is `False` and `m.down(db)` raises, mark `m` as `"dirty"` and raise `MigrationExecutionError`.
   - Returns the list of rolled-back version numbers in execution order (descending).
7. **Repair (`repair(version)`).** Removes a `"dirty"` record for `version` (raises `MigrationError` if `version` is not currently `"dirty"`). After `repair(version)`, the dirty block is cleared so `verify()`, `up()`, and `down()` can proceed.
