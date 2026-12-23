"""Read-only CLI checks against the fields consumed from sanitized captures."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from orchestra.core.errors import OrchestraError
from orchestra.providers.base import Provider, as_dict
from orchestra.providers.codex import Codex

_FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "cli"
_AGY = (
    "command.data.groups[].name",
    "command.data.groups[].buckets[].window",
    "command.data.groups[].buckets[].remaining_fraction",
    "command.data.groups[].buckets[].reset_time",
)
_MODELS = ("models[].slug", "models[].visibility", "models[].supported_reasoning_levels[].effort")
_LIMITS = ("rateLimits.credits.hasCredits", "rateLimits.credits.unlimited", "rateLimits.planType")


def _fields(data: Any, path: str) -> list[Any]:
    head, _, tail = path.partition(".")
    key = head.removesuffix("[]")
    value = as_dict(data).get(key)
    if key in ("primary", "secondary", "reset_time") and value is None:
        return []
    if key == "credits" and key in as_dict(data) and value is None:
        return []
    if head.endswith("[]"):
        if not isinstance(value, list) or not value:
            raise ValueError
        return [leaf for item in value for leaf in _fields(item, tail)]
    return _fields(value, tail) if tail else [value]


def _type(value: object) -> type:
    return float if type(value) in (int, float) else type(value)


def _compare(filename: str, data: object, fields: tuple[str, ...]) -> None:
    fixture = json.loads((_FIXTURES / filename).read_text(encoding="utf8"))
    for path in fields:
        try:
            expected = {_type(v) for v in _fields(fixture, path)}
            changed = any(_type(v) not in expected for v in _fields(data, path))
        except ValueError as exc:
            raise ValueError(f"{filename}: missing or changed {path}") from exc
        if changed:
            raise ValueError(f"{filename}: changed {path}")


async def _output(provider: Provider, *args: str) -> str:
    result = await provider.call(list(args), timeout_s=120)
    if not result.ok:
        raise ValueError("command failed")
    return result.stdout_text


async def _models(provider: Provider) -> None:
    lines = (await _output(provider, "models")).splitlines()
    if provider.name == "antigravity":
        sample = (_FIXTURES / "agy_models.txt").read_text(encoding="utf8")
        columns = max(len(line.split("\t")) for line in sample.splitlines())
        rows = [line for line in lines if "\t" in line]
        if not rows or any(len(line.split("\t")) != columns for line in rows):
            raise ValueError("agy_models.txt: expected tab-separated model rows")
    elif not any("/" in line for line in lines):
        raise ValueError("expected provider/model rows")


def _limits(response: dict[str, Any]) -> None:
    if not any(as_dict(response.get("rateLimits")).get(w) for w in ("primary", "secondary")):
        raise ValueError("missing rateLimits windows")
    fields = tuple(
        f"rateLimits.{w}.{field}"
        for w in ("primary", "secondary")
        for field in ("usedPercent", "windowDurationMins", "resetsAt")
    )
    _compare("codex_rate_limits.json", response, _LIMITS + fields)
    by_id = as_dict(response.get("rateLimitsByLimitId"))
    if "codex" in by_id:
        _compare("codex_rate_limits.json", {"rateLimits": by_id["codex"]}, fields)


async def _check(provider: Provider, name: str) -> str:
    if name == "version":
        text = await _output(provider, "--version")
        match = re.search(r"\d+\.\d+\.\d+", text)
        if not match:
            raise ValueError("expected a version number")
        return match.group()
    if name == "status":
        if provider.name == "claude-code":
            data = as_dict(json.loads(await _output(provider, "auth", "status")))
            if not isinstance(data.get("loggedIn"), bool) or not isinstance(
                data.get("authMethod"), str
            ):
                raise ValueError("expected loggedIn and authMethod")
        elif not (await provider.auth_status()).signed_in:
            raise ValueError("unrecognized or signed-out login status")
    elif isinstance(provider, Codex):
        if name == "usage":
            _limits(await provider.rpc_rate_limits())
        else:
            text = await _output(provider, "debug", "models")
            _compare("codex_models.json", json.loads(text[text.index("{") :]), _MODELS)
    elif name == "usage":
        _compare("agy_usage.json", json.loads(await _output(provider, "usage", "--json")), _AGY)
    else:
        await _models(provider)
    return "shape matches"


async def check(provider: Provider) -> list[tuple[str, bool, str]]:
    """No canary, prompt, /credits, local model server or account data in the report."""
    if not _FIXTURES.is_dir():
        raise OrchestraError(
            "--contracts compares with the recorded outputs in tests/fixtures/cli, which only a "
            "source checkout of ai-orchestra has"
        )
    commands = {
        "claude-code": ("status",),
        "codex": ("usage", "status", "models"),
        "antigravity": ("status", "usage", "models"),
        "opencode": ("models",),
    }
    rows = []
    for name in ("version", *commands.get(provider.name, ())):
        try:
            try:
                detail = await _check(provider, name)
            except Exception:  # a busy machine is no changed contract (agy, 2026-12-23)
                detail = await _check(provider, name)
        except Exception as exc:
            rows.append(
                (name, False, str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
            )
        else:
            rows.append((name, True, detail))
    return rows
