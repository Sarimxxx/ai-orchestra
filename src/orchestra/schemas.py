"""Structured answers exchanged with the agents (ADR 0005).

One pydantic model is the single source of truth: it produces the JSON Schema handed to
the CLI (``--json-schema`` / ``--output-schema``) and validates what comes back. Agent
output is untrusted data, so nothing is used before it passes validation.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

Severity = Literal["critical", "high", "medium", "low", "info"]
SEVERITY_RANK: dict[str, int] = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Finding(_Strict):
    severity: Severity
    file: str = Field(description="Repository-relative path, or empty if not file-specific")
    line: int = Field(description="1-based line in the new version, or 0 if unknown")
    title: str = Field(description="One-line summary of the problem")
    detail: str = Field(description="Why it is wrong and what breaks")
    suggestion: str = Field(description="Concrete fix")


class Review(_Strict):
    verdict: Literal["approve", "request-changes"]
    summary: str
    findings: list[Finding]


class Answer(_Strict):
    answer: str
    confidence: Literal["low", "medium", "high"]
    key_points: list[str]
    risks: list[str]


class PlanStep(_Strict):
    title: str
    files: list[str] = Field(description="Repository-relative files this step touches")
    details: str


class Plan(_Strict):
    summary: str
    steps: list[PlanStep]
    tests: list[str] = Field(description="Tests to add or run to prove the change")
    risks: list[str]


class Research(_Strict):
    answer: str
    references: list[str] = Field(description="file:line references supporting the answer")
    confidence: Literal["low", "medium", "high"]


class RaceVerdict(_Strict):
    winner: str = Field(description="Label of the best candidate, e.g. A")
    reason: str = Field(description="Why it beats the others, in one or two sentences")


class Synthesis(_Strict):
    agreements: list[str]
    disagreements: list[str]
    risks: list[str]
    recommendation: str


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON Schema accepted by all three CLIs' strict structured-output modes.

    Every property is required, no extra properties anywhere, no defaults, and nested
    models are inlined (some validators reject ``$ref``).
    """
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})

    def fix(node: Any) -> Any:
        if isinstance(node, list):
            return [fix(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return fix(definitions[node["$ref"].split("/")[-1]])
        cleaned: dict[str, Any] = {}
        for key, value in node.items():
            if key in ("default", "title"):
                continue  # schema metadata, not data
            if key == "properties" and isinstance(value, dict):
                # Keys here are field names — a field may itself be called "title".
                cleaned[key] = {name: fix(sub) for name, sub in value.items()}
            else:
                cleaned[key] = fix(value)
        if cleaned.get("type") == "object" and "properties" in cleaned:
            cleaned["additionalProperties"] = False
            cleaned["required"] = list(cleaned["properties"])
        return cleaned

    result: dict[str, Any] = fix(schema)
    return result


_FENCE = re.compile(
    r"^```(?:json)?[ \t]*\n(.*?)\n[ \t]*```", re.DOTALL | re.IGNORECASE | re.MULTILINE
)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON property")
    return obj


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant {value}")


def extract_json(text: str) -> dict[str, Any] | None:
    """One object, optionally fenced or in prose. Never unwrap a list or pick a winner."""
    fences = _FENCE.findall(text)
    if len(fences) == 1 and "{" not in _FENCE.sub("", text):
        text = fences[0]  # the prose around it may cite "[1]"
    decoder = json.JSONDecoder(object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    # Consume whole JSON values, so braces inside arrays or quoted strings never
    # become candidates. Plain prose may contain a bracketed label such as [note].
    found = None
    pos = 0
    try:
        while pos < len(text):
            if text[pos] not in '{"[':
                pos += 1
                continue
            try:
                value, pos = decoder.raw_decode(text, pos)
            except json.JSONDecodeError:
                if text[pos] == "[" and text[pos + 1 : pos + 2].isalpha():
                    pos += 1
                    continue
                return None
            if isinstance(value, str):
                continue
            if found is not None or not isinstance(value, dict):
                return None
            found = value
    except (ValueError, RecursionError):
        return None
    return found


_Model = TypeVar("_Model", bound=BaseModel)


def parse_structured(model: type[_Model], data: object) -> _Model | None:
    """Validate agent output; ``None`` if it does not match the schema."""
    return validate_structured(model, data)[0]


def validate_structured(model: type[_Model], data: object) -> tuple[_Model | None, str | None]:
    """Validate agent output; on failure also return a short reason for the user."""
    try:
        return model.model_validate(data), None
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(map(str, error['loc'])) or '<root>'}: {error['msg']}"
            for error in exc.errors()[:3]
        )
        return None, f"answer did not match the {model.__name__} schema ({problems})"
