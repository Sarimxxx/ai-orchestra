# treesync

In-memory three-way directory tree synchronization planner and executor.

## Public API

Exported from `treesync`:

- Exceptions: `SyncError(ValueError)`, `SyncConflictError(SyncError)`.
- Models:
  - `FileEntry(content: bytes, mtime: int)` (property `content_hash: str` = SHA-256 hex digest of `content`).
  - `CopyAction(side: str, src: str, dst: str)` (writes entry from opposite side to `side` at `dst`).
  - `DeleteAction(side: str, path: str)` (removes `path` from `side`).
  - `RenameAction(side: str, old: str, new: str)` (moves `old` to `new` on `side`).
  - `Conflict(kind: str, paths: tuple[str, ...], reason: str)`.
  - `SyncPlan(actions: tuple[Action, ...], conflicts: tuple[Conflict, ...], converged_updates: dict[str, FileEntry], converged_deletes: tuple[str, ...] = ())`.
  - `ApplyReport(applied: tuple[Action, ...], skipped_conflicts: tuple[Conflict, ...], dry_run: bool)`.
- Functions:
  - `build_plan(left: Mapping[str, FileEntry], right: Mapping[str, FileEntry], base: Mapping[str, FileEntry]) -> SyncPlan`
  - `apply_plan(plan: SyncPlan, left: dict[str, FileEntry], right: dict[str, FileEntry], base: dict[str, FileEntry], *, dry_run: bool = False, skip_conflicts: bool = False) -> ApplyReport`

`side` is `"left"` or `"right"`. `paths` in `Conflict` are sorted POSIX paths.

## Rules

1. **Content identity is SHA-256, not `mtime`.** Two entries are equal iff their `content_hash` matches. If both `left` and `right` modified the same path to identical content (even with different `mtime`), it converges cleanly with no conflict and `base` records the entry (using `left`'s entry when `mtime` ties, or the newer `mtime`).
2. **One-to-one rename detection.** On a given side, a deleted path `P` (present in `base`, absent on that side) and a created path `Q` (absent in `base`, present on that side) are paired as a rename `P -> Q` **only when**:
   - `side[Q].content_hash == base[P].content_hash`, AND
   - that hash appears in **exactly one** unmatched delete and **exactly one** unmatched create on that side.
   If multiple deletes or multiple creates share the same hash on that side, do **not** guess a rename; emit copy/delete actions instead.
3. **Conflicts.**
   - **Rename vs modify:** one side renames `P -> Q` while the other modifies `P` (`kind="rename_modify"`, `paths=sorted((P, Q))`).
   - **Rename vs delete:** one side renames `P -> Q` while the other deletes `P` (`kind="rename_delete"`, `paths=sorted((P, Q))`).
   - **Rename vs rename (different target):** left renames `P -> Q`, right renames `P -> R` with `Q != R` (`kind="rename_rename"`, `paths=sorted((P, Q, R))`).
   - **Rename vs create (target collision):** one side renames `P -> Q` while the other creates a different file at `Q` (`kind="rename_collision"`, `paths=sorted((P, Q))`).
   - **Modify vs modify (different content):** both sides modify `P` to different hashes (`kind="modify_modify"`, `paths=(P,)`).
   - **Modify vs delete:** one side modifies `P`, the other deletes `P` (`kind="modify_delete"`, `paths=(P,)`).
   - **Create vs create (different content):** both sides create `Q` with different hashes (`kind="create_create"`, `paths=(Q,)`).
   - If both sides rename `P -> Q` identically (same target and same content), it converges cleanly with no conflict (`base` drops `P` and records `Q`).
   - If both sides create `Q` with the same content, it converges cleanly (`base` records `Q`).
   - If both sides delete `P`, it converges cleanly (`base` drops `P`).
4. **Safe staging for renames.** Applying rename actions on a side must handle **swaps** (`a -> b`, `b -> a`) and **chains** (`a -> b`, `b -> c`) without clobbering any file's content. Stage all rename sources in memory before deleting old paths and writing new paths.
5. **Atomicity, dry-run, and `skip_conflicts`.**
   - `dry_run=True` must leave `left`, `right`, and `base` completely unchanged (no mutations of any dict) and must **not** raise on conflicts; it reports `skipped_conflicts=plan.conflicts`.
   - When `dry_run=False` and `plan.conflicts` is non-empty:
     - If `skip_conflicts=False`, raise `SyncConflictError` **without mutating** `left`, `right`, or `base`.
     - If `skip_conflicts=True`, apply only non-conflicting actions and `converged_updates`, and **never** update `base` for any path involved in a skipped conflict (so a subsequent `build_plan` still surfaces that conflict).
6. **Deterministic ordering.** `plan.actions` is sorted by `(action_type_name, side, primary_path)` and `plan.conflicts` is sorted by `(kind, paths)`.
