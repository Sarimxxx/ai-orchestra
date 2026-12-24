"""Built-in template filters (README.md, "Built-in filters")."""

from __future__ import annotations

import re
from typing import Any

from tplengine.errors import FilterError, UnknownFilterError

MISSING: Any = object()
_CALL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(?:\((.*)\))?$")
_NO_ARG_FILTERS = frozenset({"upper", "lower", "trim", "int"})


def _parse_arg(raw: str) -> str | int:
    text = raw.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return text[1:-1]
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    raise FilterError(f"invalid filter argument: {raw!r}")


def apply_filter(value: Any, spec: str) -> Any:
    match = _CALL_RE.fullmatch(spec.strip())
    if not match:
        raise FilterError(f"invalid filter syntax: {spec!r}")
    name = match.group(1)
    raw_arg = match.group(2)

    if name == "default":
        if raw_arg is None or not raw_arg.strip():
            raise FilterError("default filter requires one argument")
        fallback = _parse_arg(raw_arg)
        if value is MISSING or value is None:
            return fallback
        return value

    if name not in _NO_ARG_FILTERS:
        raise UnknownFilterError(f"unknown filter: {name!r}")
    if raw_arg is not None:
        raise FilterError(f"filter {name!r} takes no arguments")
    if value is MISSING:
        return MISSING
    if name == "upper":
        return str(value).upper()
    if name == "lower":
        return str(value).lower()
    if name == "trim":
        return str(value).strip()
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise FilterError(f"cannot convert {value!r} to int") from exc
