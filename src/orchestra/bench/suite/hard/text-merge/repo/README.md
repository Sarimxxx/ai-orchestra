# merge3

Deterministic three-way line-based text merge with line-ending normalization, trailing-newline merging, diff3 markers, and automatic conflict resolution.

## Public API

* `MergeError(ValueError)` — raised on mixed line endings within a single input or invalid `favor` value.
* `Conflict(start_line: int, base: list[str], ours: list[str], theirs: list[str])`:
  * `start_line`: **1-indexed** line number in `MergeResult.text` where `<<<<<<< <ours_label>` begins (accounting for lines added by earlier conflict markers!).
  * `base`, `ours`, `theirs`: raw line strings without line endings.
* `MergeResult(text: str, has_conflicts: bool, conflicts: list[Conflict], eol: str)`.
* `merge3(base, ours, theirs, *, ours_label="ours", theirs_label="theirs", base_label="base", diff3=False, favor=None) -> MergeResult`.
  * `favor`: `None`, `"ours"`, or `"theirs"` (any other value raises `MergeError`).

## Line Ending Rules

1. Each input (`base`, `ours`, `theirs`) must use **consistent** line endings: either all `"\r\n"` or all `"\n"`. An input containing **both** `"\r\n"` and a bare `"\n"` raises `MergeError`. (Inputs with no newline characters have EOL `None`.)
2. Content comparison ignores line endings (lines are stripped of `"\r\n"` / `"\n"`), so a pure CRLF<->LF conversion on one side never creates a content conflict.
3. **Output EOL**:
   * Determine `base_eol`, `ours_eol`, `theirs_eol` (each `"\r\n"`, `"\n"`, or `None` if that input has no newlines).
   * If `ours_eol` and `theirs_eol` are both present and equal -> use it.
   * Else if `ours_eol` is present and `ours_eol != base_eol` (and `theirs_eol == base_eol` or `theirs_eol is None`) -> use `ours_eol`.
   * Else if `theirs_eol` is present and `theirs_eol != base_eol` (and `ours_eol == base_eol` or `ours_eol is None`) -> use `theirs_eol`.
   * Else if `base_eol` is present -> use `base_eol`.
   * Else if `ours_eol` is present -> use `ours_eol`.
   * Else if `theirs_eol` is present -> use `theirs_eol`.
   * Else -> default to `"\n"`.
4. **Trailing newline** is three-way merged independently of content lines:
   * Let `b_nl`, `o_nl`, `t_nl` be booleans indicating whether each input ends with a newline (`"\r\n"` or `"\n"`).
   * If `o_nl == t_nl` -> `out_nl = o_nl`.
   * Else if `o_nl == b_nl` -> `out_nl = t_nl`.
   * Else -> `out_nl = o_nl`.
   * If the merged output has zero lines, `MergeResult.text` is always `""`.
   * If the last emitted chunk is a conflict marker block (ending with `>>>>>>> <theirs_label>`), it ends with `output_eol` when `out_nl` is `True` or when there are subsequent lines; if `out_nl` is `False` and it is at EOF, no trailing newline is appended after `>>>>>>> <theirs_label>`.

## Merge Region Rules

1. Use `difflib.SequenceMatcher(None, base_lines, side_lines, autojunk=False)` to align both `ours` and `theirs` against `base` (so repeated lines in large files are never treated as junk).
2. A base line `i` is a **sync anchor** iff it is matched as equal (unchanged) in **both** `ours` and `theirs`.
3. Sync anchors partition the three inputs into alternating:
   * Sync regions (unchanged in all three -> emit `base` lines).
   * Non-sync regions `(base_span, ours_span, theirs_span)` between consecutive sync anchors (and at file start/end):
     * If `ours_span == theirs_span` (including both equal to `base_span`, or both making the **exact same** edit/insertion/deletion) -> emit `ours_span` cleanly (no conflict).
     * Else if `ours_span == base_span` -> emit `theirs_span`.
     * Else if `theirs_span == base_span` -> emit `ours_span`.
     * Else (both changed differently, including differing insertions at the same offset or adjacent edits with no unchanged sync line between them) -> **conflict**!
4. Conflict handling:
   * When `favor == "ours"`: emit `ours_span` cleanly; do not record a `Conflict` (`has_conflicts=False`, `conflicts=[]`).
   * When `favor == "theirs"`: emit `theirs_span` cleanly; do not record a `Conflict` (`has_conflicts=False`, `conflicts=[]`).
   * When `favor is None`: emit conflict markers and record `Conflict(start_line=current_1based_line, base=base_span, ours=ours_span, theirs=theirs_span)`:
     * Standard (`diff3=False`):
       * `<<<<<<< <ours_label>`
       * `<ours lines>`
       * `=======`
       * `<theirs lines>`
       * `>>>>>>> <theirs_label>`
     * `diff3=True`:
       * `<<<<<<< <ours_label>`
       * `<ours lines>`
       * `||||||| <base_label>`
       * `<base lines>`
       * `=======`
       * `<theirs lines>`
       * `>>>>>>> <theirs_label>`
5. `MergeResult.has_conflicts` is `bool(conflicts)`.
