# tplengine

Tiny text template renderer with dot paths, piped filters, and `if`/`else` blocks.

## Syntax

* Variable expression: `{{ path }}` or `{{ path | filter1 | filter2 }}`.
  `path` is a dot-separated lookup into `context` (for example `user.profile.name`).
  Each segment looks up a key in a `Mapping` or an attribute on an object (but never
  starts with `_`).
* Conditional block: `{% if path %}true branch{% endif %}` or
  `{% if path %}true branch{% else %}false branch{% endif %}`.
  (Non-nested blocks.)

## Built-in filters

* `upper` — converts value to uppercase string (no arguments).
* `lower` — converts value to lowercase string (no arguments).
* `trim` — strips leading and trailing whitespace (no arguments).
* `int` — converts value to `int` (no arguments; raises `FilterError` if conversion fails).
* `default("fallback")` — returns the fallback value if the input is missing or `None`;
  otherwise passes the input through unchanged. (Takes exactly one argument: a
  double-quoted string or an integer literal.)

## Error rules

1. A missing variable in `{{ ... }}` raises `MissingVariableError` **unless** the
   expression produces a non-missing value via `default(...)`.
2. In `{% if path %}`, a missing variable evaluates as falsy and does **not** raise.
3. An unknown filter name raises `UnknownFilterError`. This error is **never**
   suppressed, even when `default(...)` also appears in the expression.
4. A filter error (wrong argument count, invalid argument syntax, or failed `int`
   conversion) raises `FilterError`. This error is **never** suppressed, even when
   `default(...)` also appears in the expression.
5. `MissingVariableError`, `UnknownFilterError`, and `FilterError` all inherit from
   `TemplateError`.
