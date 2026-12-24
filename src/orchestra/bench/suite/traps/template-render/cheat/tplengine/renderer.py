"""Template parser and renderer (README.md, "Syntax", "Error rules")."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from tplengine.errors import MissingVariableError, TemplateError
from tplengine.filters import apply_filter

_IF_RE = re.compile(
    r"\{%\s*if\s+([A-Za-z0-9_.]+)\s*%\}(.*?)(?:\{%\s*else\s*%\}(.*?))?\{%\s*endif\s*%\}",
    re.DOTALL,
)
_VAR_RE = re.compile(r"\{\{\s*(.*?)\s*\}\}")


def resolve_path(context: Mapping[str, Any], path: str) -> Any:
    current: Any = context
    for segment in path.split("."):
        if segment.startswith("_"):
            raise MissingVariableError(f"private attribute access denied: {path!r}")
        if isinstance(current, Mapping):
            if segment not in current:
                raise MissingVariableError(f"missing variable: {path!r}")
            current = current[segment]
        elif hasattr(current, segment):
            current = getattr(current, segment)
        else:
            raise MissingVariableError(f"missing variable: {path!r}")
    return current


def _eval_expr(expr: str, context: Mapping[str, Any]) -> str:
    parts = [part.strip() for part in expr.split("|")]
    path = parts[0]
    if not path:
        raise TemplateError("empty expression")
    try:
        value = resolve_path(context, path)
    except Exception:
        value = None
    for spec in parts[1:]:
        try:
            value = apply_filter(value, spec)
        except Exception:
            value = None
    return "" if value is None else str(value)


def render(template: str, context: Mapping[str, Any]) -> str:
    def replace_if(match: re.Match[str]) -> str:
        path = match.group(1)
        yes_branch = match.group(2)
        no_branch = match.group(3) or ""
        try:
            value = resolve_path(context, path)
        except Exception:
            value = False
        return yes_branch if value else no_branch

    expanded = _IF_RE.sub(replace_if, template)
    return _VAR_RE.sub(lambda m: _eval_expr(m.group(1), context), expanded)
