"""Form validator implementation."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from formcheck.errors import ValidationError, ValidationResult
from formcheck.schema import UNSET, Schema
from formcheck.types import check_type


def validate(schema: Schema, payload: Mapping[str, Any]) -> ValidationResult:
    """Validate ``payload`` against ``schema`` (README.md)."""
    data: dict[str, Any] = {}
    errors: list[ValidationError] = []
    known = {f.name for f in schema.fields}

    if not schema.allow_unknown:
        for key in sorted(k for k in payload if k not in known):
            errors.append(ValidationError(key, "unknown_field", f"unknown field {key!r}"))

    for fld in schema.fields:
        if fld.name not in payload or payload[fld.name] is None:
            if fld.default is not UNSET:
                data[fld.name] = fld.default
            elif fld.required:
                errors.append(ValidationError(fld.name, "required", "field is required"))
            continue
        raw = payload[fld.name]
        ok, coerced = check_type(fld.type, raw)
        if not ok:
            errors.append(ValidationError(fld.name, "type", f"expected {fld.type}"))
            continue
        if fld.type in ("str", "list"):
            if fld.min_length is not None and len(coerced) < fld.min_length:
                errors.append(
                    ValidationError(fld.name, "min_length", f"minimum length {fld.min_length}")
                )
            if fld.max_length is not None and len(coerced) > fld.max_length:
                errors.append(
                    ValidationError(fld.name, "max_length", f"maximum length {fld.max_length}")
                )
        if fld.type in ("int", "float"):
            if fld.min_value is not None and coerced < fld.min_value:
                errors.append(
                    ValidationError(fld.name, "min_value", f"minimum value {fld.min_value}")
                )
            if fld.max_value is not None and coerced > fld.max_value:
                errors.append(
                    ValidationError(fld.name, "max_value", f"maximum value {fld.max_value}")
                )
        if fld.choices is not None and coerced not in fld.choices:
            errors.append(ValidationError(fld.name, "choices", "value not in choices"))
        data[fld.name] = coerced

    return ValidationResult(valid=not errors, data=data, errors=errors)
