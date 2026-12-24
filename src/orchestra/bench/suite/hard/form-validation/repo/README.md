# formcheck

Schema-based form validator with strict types, nested objects, lists, conditional fields, and deterministic error paths.

## Public API

* `Condition(field: str, op: str, value: Any)` — `op` in `{"eq", "ne", "in", "truthy"}`.
* `Field(name, type, required=False, default=UNSET, when=None, min_length=None, max_length=None, min_value=None, max_value=None, choices=None, sub_schema=None, item_schema=None)`.
  * Supported `type` strings: `"str"`, `"int"`, `"float"`, `"bool"`, `"list"`, `"object"`.
* `Schema(fields: Sequence[Field], allow_unknown: bool = False)`.
* `ValidationError(path: str, code: str, message: str)` — immutable dataclass.
* `ValidationResult(valid: bool, data: dict[str, Any], errors: list[ValidationError])`.
* `UNSET` — sentinel for "no default provided".
* `validate(schema: Schema, payload: Mapping[str, Any]) -> ValidationResult`.

## Type Rules (Strict)

* `"str"`: `isinstance(v, str)`.
* `"int"`: `isinstance(v, int) and not isinstance(v, bool)`.
* `"float"`: `(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v))`. Stored normalized as `float(v)`.
* `"bool"`: `isinstance(v, bool)`.
* `"list"`: `isinstance(v, list)`.
* `"object"`: `isinstance(v, dict)`.

Type mismatch error code: `"type"`.

## Path Formatting & Error Order

1. Root fields: `"email"`.
2. Nested object fields: `"address.zip"`.
3. List items: `"items[0]"`, `"items[2].price"`.
4. Traversal order (deterministic):
   * Unknown keys (when `allow_unknown=False`) at the current object level are reported first in **sorted alphabetical** order with code `"unknown_field"`.
   * Then schema fields are processed in **declaration order**.
   * For lists, items are validated in index order `0 .. len(items) - 1`.
5. Collect **all** errors — do not stop at the first error. Even if a list fails `min_length` or `max_length`, still validate its items against `item_schema`.

## Conditional Field Rules

A field with `when=Condition(field, op, value)`:

1. If `Condition.field` starts with `"$."`, look up the field name after `"$."` in the **root** normalized data dict (already populated with earlier root fields' defaults and validated values). Otherwise look up in the **sibling** normalized data dict at the current object level (already populated with earlier sibling defaults/values).
2. Supported operators:
   * `"eq"`: type-strict equality (`bool` != `int`)
   * `"ne"`: negation of type-strict equality
   * `"in"`: `actual in value` (false if `actual` missing)
   * `"truthy"`: `bool(actual)` (false if `actual` missing)
3. When the condition is **active** (`True`): validate the field normally (apply `default` if omitted, enforce `required`, type, constraints, nested schema).
4. When the condition is **inactive** (`False`):
   * Do **not** require the field and do **not** apply its `default`.
   * Omit it from the normalized `data` dict.
   * If the caller supplied the key with a **non-`None`** value, record error code `"unexpected_conditional"`.
   * If the caller supplied the key with value `None`, ignore it (no error, omitted from `data`).

## Constraints, Defaults & Isolation

1. Omitted field (key absent or value is `None`):
   * If `default is not UNSET`: store a **deep copy** of `default` in normalized `data` (so mutable defaults like `[]` or `{}` are never shared across calls).
   * Else if `required=True`: record error code `"required"`.
   * Else: omit from `data` (no error).
2. Constraints:
   * `"str"` / `"list"`: `min_length` -> code `"min_length"`, `max_length` -> code `"max_length"`.
   * `"int"` / `"float"`: `min_value` -> code `"min_value"`, `max_value` -> code `"max_value"`.
   * `choices` (if not `None`): value must be in `choices` -> code `"choices"`.
3. `sub_schema` (for `"object"`) and `item_schema` (for `"list"`): recurse with extended path prefix (`f"{path}."` or `f"{path}[{i}]"`). Unknown keys inside nested objects and list item objects are checked according to each nested schema's own `allow_unknown`.
4. `validate()` must **never** mutate the caller's input `payload` or any mutable default stored on a `Field`, and `result.data` shares no list or dict with either: changing the result later changes neither of them.
5. With `allow_unknown=True`, unknown keys of that object level are kept in the normalized `data` as they are (deep-copied).
6. `result.valid` is `True` iff `result.errors == []`.
