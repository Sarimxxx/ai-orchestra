# tabfmt

Plain-text table report formatter.

## API

* `Column(name, align="auto", max_width=None, thousands=False)`
  * `name: str` — column header text.
  * `align: str` — `"auto"`, `"left"`, or `"right"` (any other value raises `ValueError`).
  * `max_width: int | None` — optional maximum cell width (`>= 1` if set, else `ValueError`).
  * `thousands: bool` — when `True`, format `int` values (excluding `bool`) with `,`
    thousands separators (for example `1200` -> `"1,200"`).
* `render_report(title, columns, rows, totals=None) -> str`

## Formatting rules

1. **Cell values**: `None` formats as `""`. When `thousands=True` and a value is an
   `int` (and not a `bool`), format with `f"{value:,}"`. All other values use `str(value)`.
2. **Truncation**: if `column.max_width` is set and a formatted string (header, data
   cell, or total cell) is longer than `max_width`:
   * if `max_width >= 4`, replace with `text[:max_width - 3] + "..."`;
   * otherwise truncate to `text[:max_width]`.
3. **Alignment**:
   * `"auto"` chooses `"right"` if there is at least one non-empty data value (`value` is
     neither `None` nor `""`) in that column and every non-empty data value is an `int` or
     `float` (excluding `bool`); otherwise `"left"`.
   * Headers and totals use the same alignment as their column.
4. **Column width**: `max` length among the column's truncated header, data cells, and
   total cell (if `totals` is given).
5. **Layout**:
   * Line 1: `title`
   * Line 2: empty line (`""`)
   * Line 3: header row formatted as `"| " + " | ".join(cells) + " |"`
   * Line 4: separator row with `"-"` repeated for each column width (`"| --- | ... |"`)
   * Data rows formatted like the header row
   * If `totals` is provided: another separator row, then the totals row
   * Lines are joined with `"\n"` with no trailing newline.
