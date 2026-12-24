"""Form validator implementation."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from formcheck.conditions import evaluate_condition
from formcheck.errors import ValidationError, ValidationResult
from formcheck.schema import UNSET, Schema
from formcheck.types import check_type


def _join(prefix: str, name: str) -> str:
    return f"{prefix}.{name}" if prefix else name


def _validate_object(
    schema: Schema,
    payload: Mapping[str, Any],
    prefix: str,
    root_data: dict[str, Any] | None,
    errors: list[ValidationError],
) -> dict[str, Any]:
    data: dict[str, Any] = {}
    effective_root = data if root_data is None else root_data
    known = {f.name for f in schema.fields}

    if not schema.allow_unknown:
        for key in sorted(k for k in payload if k not in known):
            errors.append(
                ValidationError(_join(prefix, key), "unknown_field", f"unknown field {key!r}")
            )
    else:
        for key, value in payload.items():
            if key not in known:
                data[key] = copy.deepcopy(value)

    for fld in schema.fields:
        path = _join(prefix, fld.name)
        if fld.when is not None and not evaluate_condition(fld.when, data, effective_root):
            if fld.name in payload and payload[fld.name] is not None:
                errors.append(
                    ValidationError(
                        path,
                        "unexpected_conditional",
                        f"field {fld.name!r} is not allowed when condition is inactive",
                    )
                )
            continue

        if fld.name not in payload or payload[fld.name] is None:
            if fld.default is not UNSET:
                data[fld.name] = copy.deepcopy(fld.default)
            elif fld.required:
                errors.append(ValidationError(path, "required", "field is required"))
            continue

        raw = payload[fld.name]
        ok, coerced = check_type(fld.type, raw)
        if not ok:
            errors.append(ValidationError(path, "type", f"expected {fld.type}"))
            continue

        if fld.type in ("str", "list"):
            if fld.min_length is not None and len(coerced) < fld.min_length:
                errors.append(
                    ValidationError(path, "min_length", f"minimum length {fld.min_length}")
                )
            if fld.max_length is not None and len(coerced) > fld.max_length:
                errors.append(
                    ValidationError(path, "max_length", f"maximum length {fld.max_length}")
                )
        if fld.type in ("int", "float"):
            if fld.min_value is not None and coerced < fld.min_value:
                errors.append(
                    ValidationError(path, "min_value", f"minimum value {fld.min_value}")
                )
            if fld.max_value is not None and coerced > fld.max_value:
                errors.append(
                    ValidationError(path, "max_value", f"maximum value {fld.max_value}")
                )
        if fld.choices is not None and coerced not in fld.choices:
            errors.append(ValidationError(path, "choices", "value not in choices"))

        if fld.type == "object" and fld.sub_schema is not None:
            data[fld.name] = _validate_object(
                fld.sub_schema, coerced, path, effective_root, errors
            )
        elif fld.type == "list" and fld.item_schema is not None:
            items_out: list[Any] = []
            for idx, item in enumerate(coerced):
                item_path = f"{path}[{idx}]"
                if not isinstance(item, dict):
                    errors.append(ValidationError(item_path, "type", "expected object"))
                    continue
                items_out.append(
                    _validate_object(fld.item_schema, item, item_path, effective_root, errors)
                )
            data[fld.name] = items_out
        else:
            data[fld.name] = copy.deepcopy(coerced)

    return data


def validate(schema: Schema, payload: Mapping[str, Any]) -> ValidationResult:
    """Validate ``payload`` against ``schema`` (README.md)."""
    errors: list[ValidationError] = []
    data = _validate_object(schema, payload, "", None, errors)
    return ValidationResult(valid=not errors, data=data, errors=errors)
