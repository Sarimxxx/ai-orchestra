# linediff

Minimal line-by-line diff utility based on longest common subsequence (LCS).

## API

* `lcs_length(old, new) -> int`: returns the length of the longest common subsequence
  between the sequences of strings `old` and `new`.
* `diff_lines(old, new) -> list[tuple[str, str]]`: returns an ordered list of edit
  operations `("equal", line)`, `("delete", line)`, or `("insert", line)`.
* `apply_diff(old, ops) -> list[str]`: replays `ops` against `old` to produce the `new`
  lines. Raises `ValueError` if an operation does not match `old` or if `ops` has an
  unknown tag or leaves trailing unconsumed lines in `old`.
* `format_diff(ops) -> str`: formats operations with `"  "`, `"- "`, and `"+ "`
  prefixes, joined by `"\n"`.

## Requirements

1. **Minimal edits**: the number of `"equal"` operations returned by `diff_lines(old, new)`
   equals `lcs_length(old, new)`.
2. **Round-trip fidelity**: `apply_diff(old, diff_lines(old, new)) == list(new)` for all
   inputs, including empty sequences and completely disjoint sequences.
3. **Large inputs**: `lcs_length` and `diff_lines` must handle inputs of several thousand
   lines (including files with long unchanged regions around an edited block) without
   hitting Python's recursion limit.
