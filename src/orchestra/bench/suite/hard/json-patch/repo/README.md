# jpatch

RFC 6902 JSON Patch engine with RFC 6901 pointer validation, atomic in-place
application, and exact inverse patch generation.

## Public API

Exported from `jpatch`:

- Exceptions:
  - `PatchError(ValueError)`
  - `PatchPointerError(PatchError)`
  - `PatchTestError(PatchError)`
  - `PatchConflictError(PatchError)`
- Functions:
  - `parse_pointer(pointer: str) -> list[str]`
  - `format_pointer(tokens: Sequence[str]) -> str`
  - `apply_patch(doc: Any, ops: Sequence[Mapping[str, Any]]) -> Any`
  - `apply_patch_inplace(doc: Any, ops: Sequence[Mapping[str, Any]]) -> Any`
  - `apply_with_inverse(doc: Any, ops: Sequence[Mapping[str, Any]]) -> tuple[Any, list[dict[str, Any]]]`

## Rules

1. **RFC 6901 JSON Pointers.**
   - `""` refers to the root document and parses to `[]`.
   - Any non-empty pointer must start with `/`; otherwise raise `PatchPointerError`.
   - Escape sequences are decoded in exact order: `~1` -> `/` **then** `~0` -> `~` (so `~01` becomes `~1`, not `/`). Any `~` not followed by `0` or `1` raises `PatchPointerError`.
   - `format_pointer(tokens)` encodes `~` -> `~0` then `/` -> `~1` (`[]` -> `""`).
   - Array index tokens must be canonical non-negative integers: `"0"` or digits with no leading zero (`"01"`, `"-1"`, `"1a"` raise `PatchPointerError`).
   - The append token `"-"` is valid **only** as the final token of `add`, or of `path` in `move`/`copy` (not `remove`, `replace`, `test`, `from`, or intermediate segments).
2. **Operations.** Every operation dict must have `"op"` and string `"path"`. Missing required fields or unknown ops raise `PatchError`.
   - `add`: inserts into an object (overwriting if key exists), inserts into an array at `0 <= idx <= len(arr)` or appends at `"-"`, or replaces the root when `path == ""`. Value is deep-copied.
   - `remove`: removes an existing object key or array element (`PatchPointerError` if missing, or if `path == ""`).
   - `replace`: replaces an existing object key, array element, or root `""` (`PatchPointerError` if missing). Value is deep-copied.
   - `move`: requires string `"from"`. Forbids moving a node into its own proper descendant (`PatchConflictError`). A self-move (`from == path`) is allowed if `from` exists and is a no-op. Otherwise removes `from` and adds it at `path`.
   - `copy`: requires string `"from"`. Deep-copies the value at `from` and adds it at `path` (mutating the copy must never mutate the source).
   - `test`: checks **strict JSON equality**: `bool` is distinct from `int`/`float` (`True != 1`, `False != 0`, `1 == 1.0`), compared recursively on lists and dicts (key order ignored). Failure raises `PatchTestError`. Missing path raises `PatchPointerError`.
3. **Immutability and atomicity.**
   - `apply_patch(doc, ops)` must **never** mutate `doc` (or any nested container inside it), whether it succeeds or fails.
   - `apply_patch_inplace(doc, ops)` mutates `doc` directly on success (returning `doc` for non-root-replacing patches; for root replacement returning the new root). If **any** operation fails, `doc` and all nested containers must be completely rolled back to their exact pre-patch state before raising.
4. **Inverse patches (`apply_with_inverse`).**
   - Returns `(patched_doc, inverse_ops)` without mutating input `doc`.
   - Applying `apply_patch(patched_doc, inverse_ops)` must reproduce the original `doc` with exact JSON types (`bool` vs `int` preserved):
     - `add` creating a new key -> `remove` that key.
     - `add` overwriting an existing object key -> `replace` with the old value.
     - `add` into an array at index `i` (or `"-"` appended at concrete index `n`) -> `remove` at that concrete integer index.
     - `remove` from object or array -> `add` old value at `path`.
     - `replace` (including root `""`) -> `replace` with old value.
     - `move` (when `from != path`): if `path` was an existing object key overwritten by the move, inverse moves back **and** restores the overwritten key; otherwise moves back from concrete destination index/key to `from`. A move to the root (`path == ""`) drops the rest of the document, so its inverse is `replace` of the root with the whole document before the move.
     - `copy` -> same inverse as `add` at destination.
     - `test` -> omitted from `inverse_ops`.
   - `inverse_ops` are ordered so sequential application undoes operations in reverse order.
