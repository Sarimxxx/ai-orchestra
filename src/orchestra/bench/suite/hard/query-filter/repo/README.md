# qfilter

Small boolean filter language over mapping records with dotted field paths,
operator precedence, string escaping, and SQL-style three-valued NULL logic.

## Public API

Exported from `qfilter`:

- Exceptions: `FilterError(ValueError)`, `FilterSyntaxError(FilterError)`.
- Functions:
  - `parse(expr: str) -> Expr`
  - `evaluate(expr: str | Expr, record: Mapping[str, Any]) -> bool | None`
  - `matches(expr: str | Expr, record: Mapping[str, Any]) -> bool`
  - `filter_records(expr: str | Expr, records: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]`

## Rules

1. **Syntax and case sensitivity.**
   - Keywords (`AND`, `OR`, `NOT`, `IS`, `NULL`, `IN`, `TRUE`, `FALSE`) are **case-insensitive**.
   - Field names (including dotted paths like `user.name`) and string literal values are **case-sensitive**.
   - Trailing unexpected tokens or unclosed parentheses raise `FilterSyntaxError`.
   - Empty or whitespace-only expressions raise `FilterSyntaxError`.
2. **Double-quoted string escapes.**
   - Supported escapes inside `"..."`: `\"` -> `"`, `\\` -> `\`, `\n` -> newline, `\t` -> tab.
   - Any other escape sequence (such as `\q`) or an unterminated string raises `FilterSyntaxError`.
   - Escaped trailing backslash (`"a\\"`) closes the string cleanly and evaluates to `a\`.
3. **Operator precedence (highest to lowest).**
   1. Parentheses `( ... )`
   2. Comparisons and predicates: `=`, `!=`, `<`, `<=`, `>`, `>=`, `~` (regex search with `re.search`, invalid regex raises `FilterSyntaxError`), `IN (v1, v2, ...)`, `IS NULL`, `IS NOT NULL`
   3. `NOT` (unary prefix, right-associative so `NOT NOT x` is valid)
   4. `AND` (left-associative)
   5. `OR` (left-associative)
4. **Dotted field resolution.**
   - `a.b.c` traverses nested `Mapping` objects.
   - If any key is missing, the value is `None`, or an intermediate value is not a `Mapping`, the field resolves to `NULL` (`None`).
5. **Three-valued logic (3VL: `True`, `False`, `None` = UNKNOWN).**
   - `matches(expr, record)` returns `evaluate(expr, record) is True` (so `None` does **not** match).
   - `filter_records(expr, records)` keeps records where `matches(expr, record)` is `True`, preserving input order.
   - `IS NULL` yields `True` iff the field resolves to `None`; `IS NOT NULL` yields `True` iff it does not. Neither ever returns `None`.
   - Any binary comparison (`=`, `!=`, `<`, `<=`, `>`, `>=`, `~`) where either operand is `None` yields `None`.
   - `NOT True` -> `False`, `NOT False` -> `True`, `NOT None` -> `None`.
   - `AND`: `False AND anything` -> `False` (including `False AND None` -> `False`); `True AND None` -> `None`; `None AND None` -> `None`; `True AND True` -> `True`.
   - `OR`: `True OR anything` -> `True` (including `True OR None` -> `True`); `False OR None` -> `None`; `None OR None` -> `None`; `False OR False` -> `False`.
   - `x IN (v1, v2, ...)` behaves as the `OR` of `x = v1`, `x = v2`, ...:
     - `x IN ()` (empty list) is `False` (even if `x` is `None`).
     - `5 IN (5, NULL)` -> `True`.
     - `5 IN (1, NULL)` -> `None` (so `NOT (5 IN (1, NULL))` -> `None`, and `matches` returns `False`).
     - `NULL IN (1, 2)` -> `None`.
6. **Strict type comparisons.**
   - `bool` is distinct from `int`/`float` (`True = 1` is `False`, `False = 0` is `False`, `True != 1` is `True`).
   - Numeric `int` and `float` compare by value (`1 = 1.0` is `True`, `1 < 1.5` is `True`).
   - Ordered comparisons (`<`, `<=`, `>`, `>=`) between incompatible types (e.g. `str` vs `int`, `bool` vs `int`, `str` vs `bool`) yield `None` (`UNKNOWN`), never `TypeError`.
   - Regex match `~` requires both operands to be `str`; otherwise (non-`None` wrong type) yields `False`.
