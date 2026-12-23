"""Claude Code (``claude``) on a Claude subscription.

Verified on claude 2.1.346 (2026-12-13):

* ``claude -p --output-format stream-json --verbose`` emits a ``rate_limit_event`` with
  ``unifiedWindows.five_hour`` / ``seven_day`` utilisation. An optional local status line
  file supplies the same information before a run.
* ``--permission-mode plan`` silently swaps the requested model; read-only is enforced
  with ``--tools Read,Grep,Glob`` + ``--permission-mode dontAsk`` instead.
* ``init.apiKeySource == "none"`` and ``auth status → authMethod == "claude.ai"`` prove
  the subscription is used. ``auth status`` also reports ``subscriptionType`` (``pro``,
  ``max``, …; re-checked 2026-12-16), which gives :attr:`AuthStatus.plan`.
"""

from __future__ import annotations

import json
import tempfile
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from orchestra.core.config import ClaudeCodeSettings
from orchestra.core.models import QuotaSnapshot, QuotaWindow, WindowKind
from orchestra.core.process import ProcessResult
from orchestra.core.progress import describe_tool
from orchestra.providers.base import (
    AuthStatus,
    ModelInfo,
    Provider,
    ProviderError,
    TaskRequest,
    TaskResult,
    as_dict,
    as_str,
    clamp_fraction,
    classify_failure,
    epoch_to_datetime,
    iter_json_lines,
    plan_kind,
)

_EFFORTS = ("low", "medium", "high", "xhigh", "max")
_ALIASES = (
    ("haiku", "Claude Haiku"),
    ("sonnet", "Claude Sonnet"),
    ("opus", "Claude Opus"),
    ("fable", "Claude Fable"),
)
_READ_ONLY_TOOLS = "Read,Grep,Glob"
_WRITE_TOOLS = "Read,Grep,Glob,Edit,Write"
_WINDOWS: tuple[tuple[str, WindowKind], ...] = (("five_hour", "5h"), ("seven_day", "weekly"))
POOL = "claude"


class ClaudeCode(Provider):
    name: ClassVar = "claude-code"
    binary: ClassVar = "claude"
    label: ClassVar = "Claude Code"
    direct_quota: ClassVar = False
    workspace_write: ClassVar = True
    probe_model: ClassVar = "haiku"
    default_model: ClassVar = "sonnet"
    default_effort: ClassVar = "medium"
    vendor: ClassVar = "anthropic"
    aliases: ClassVar = ("claude",)
    overage_hint: ClassVar = "keep Claude 'usage credits' off (claude.ai → Settings → Usage)"
    install_hint: ClassVar = "npm install -g @anthropic-ai/claude-code"
    login_hint: ClassVar = "claude auth login --claudeai   (Claude subscription, not Console)"

    async def auth_status(self) -> AuthStatus:
        result = await self.call(["auth", "status"], timeout_s=60)
        try:
            data = json.loads(result.stdout_text)
        except json.JSONDecodeError:
            return AuthStatus(
                signed_in=False,
                subscription=False,
                method="unknown",
                detail=result.stderr_text.strip()[:200],
            )
        data = as_dict(data)
        method = str(data.get("authMethod", "unknown"))
        first_party = data.get("apiProvider", "firstParty") == "firstParty"
        subscription = method == "claude.ai" and first_party
        name = as_str(data.get("subscriptionType")) if subscription else ""
        return AuthStatus(
            signed_in=bool(data.get("loggedIn")),
            subscription=subscription,
            method=method,
            plan=plan_kind(name) if subscription else ("key" if "key" in method.lower() else None),
            plan_name=name,
        )

    async def catalog(self) -> list[ModelInfo]:
        return [
            ModelInfo(id=alias, family=alias, label=label, efforts=_EFFORTS, pool=POOL)
            for alias, label in _ALIASES
            if not self.is_blocked(alias)
        ]

    @property
    def usage_file(self) -> Path | None:
        return self.settings.usage_file if isinstance(self.settings, ClaudeCodeSettings) else None

    @property
    def reads_quota(self) -> bool:
        return self.usage_file is not None

    async def quota(self) -> list[QuotaSnapshot]:
        path = self.usage_file
        if path is None:
            return []
        try:
            return [_read_usage(usage_path(path))]
        except (OSError, ValueError, OverflowError, RecursionError) as exc:
            raise ProviderError(
                "invalid-output", f"unavailable or stale Claude usage_file: {path}"
            ) from exc

    @classmethod
    def pool_of_model(cls, model: str | None) -> str:  # noqa: ARG003 - one pool for all
        return POOL

    def build_run(self, request: TaskRequest, scratch: Path) -> tuple[list[str], bytes]:
        args = [
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--strict-mcp-config",
            # Never load the repository's .claude/settings*.json: its hooks are shell
            # commands and the repository is untrusted. Only the user's own settings.
            "--setting-sources",
            "user",
            "--model",
            request.model or self.default_model,
        ]
        if request.effort:
            args += ["--effort", request.effort]
        if request.json_schema is not None:
            args += ["--json-schema", json.dumps(request.json_schema, separators=(",", ":"))]
        if request.access == "read-only":
            args += ["--permission-mode", "dontAsk", "--tools", _READ_ONLY_TOOLS]
        else:
            args += ["--permission-mode", "acceptEdits", "--tools", _WRITE_TOOLS]
        return args, request.prompt.encode("utf-8")

    def progress_text(self, event: Mapping[str, Any], cwd: Path) -> str | None:
        """``assistant`` messages carry ``tool_use`` items (``Read``, ``Bash``, ``Grep``…)."""
        if event.get("type") != "assistant":
            return None
        content = as_dict(event.get("message")).get("content")
        if not isinstance(content, list):
            return None
        steps = [
            describe_tool(item.get("name"), item.get("input"), cwd)
            for item in content
            if isinstance(item, dict)
            and item.get("type") == "tool_use"
            and item.get("name") != "StructuredOutput"  # how --json-schema answers, not a step
        ]
        return "; ".join(step for step in steps if step) or None

    def parse_run(self, result: ProcessResult, request: TaskRequest) -> TaskResult:
        if result.killed:
            return self.timeout_result(result, request)
        final: dict[str, Any] | None = None
        rate_info: dict[str, Any] | None = None
        model = request.model
        api_key_source: str | None = None
        for event in iter_json_lines(result.stdout_text):
            kind = event.get("type")
            if kind == "result":
                final = event
            elif kind == "rate_limit_event" and isinstance(event.get("rate_limit_info"), dict):
                rate_info = event["rate_limit_info"]
            elif kind == "system" and event.get("subtype") == "init":
                model = str(event.get("model") or model)
                api_key_source = event.get("apiKeySource")
        warnings: list[str] = []
        if api_key_source not in (None, "none"):
            warnings.append(f"Claude Code used an API key ({api_key_source}), not the subscription")
        quota: tuple[QuotaSnapshot, ...] = ()
        if rate_info is not None:
            quota = (quota_from_rate_info(rate_info),)
            if rate_info.get("isUsingOverage"):
                warnings.append("Claude reports paid overage in use (usage credits)")
        if final is None:
            message = result.stderr_text.strip() or "no result event in Claude Code output"
            return TaskResult(
                provider=self.name,
                ok=False,
                text="",
                model=model,
                error=classify_failure(message) if result.stderr_text.strip() else "invalid-output",
                error_message=message[:2000],
                duration_s=result.duration_s,
                quota=quota,
                warnings=tuple(warnings),
            )
        usage_map = final.get("modelUsage")
        if isinstance(usage_map, dict) and usage_map:
            model = next(iter(usage_map))
        usage = as_dict(final.get("usage"))
        tokens = {
            "input": int(usage.get("input_tokens", 0) or 0),
            "output": int(usage.get("output_tokens", 0) or 0),
        }
        denials = final.get("permission_denials") or []
        if denials:
            warnings.append(f"{len(denials)} tool call(s) were denied by the read-only policy")
        text = as_str(final.get("result"))
        if final.get("is_error") or final.get("subtype") != "success":
            detail = text or "; ".join(map(str, final.get("errors") or [])) or "error result"
            kind = "quota" if final.get("api_error_status") == 429 else classify_failure(detail)
            return TaskResult(
                provider=self.name,
                ok=False,
                text=text,
                model=model,
                error=kind,
                error_message=detail[:2000],
                duration_s=result.duration_s,
                usage=tokens,
                quota=quota,
                warnings=tuple(warnings),
            )
        structured = final.get("structured_output")
        return TaskResult(
            provider=self.name,
            ok=True,
            structured=structured if isinstance(structured, dict) else None,
            text=text,
            model=model,
            duration_s=result.duration_s,
            usage=tokens,
            quota=quota,
            warnings=tuple(warnings),
        )


def usage_path(path: Path) -> Path:
    path = path.expanduser()
    if not path.is_absolute():
        raise ProviderError("invalid-output", "usage_file needs an absolute path or ~/...")
    return path


def _read_usage(path: Path) -> QuotaSnapshot:
    data = as_dict(json.loads(path.read_text(encoding="utf-8-sig")))
    updated = data.get("updated_at")
    observed = (
        datetime.fromisoformat(updated) if isinstance(updated, str) else epoch_to_datetime(updated)
    )
    if observed is None or observed.tzinfo is None:
        raise ValueError("missing timestamp")
    snapshot = _usage_snapshot(data, observed)
    if not snapshot.current(datetime.now(UTC)):
        raise ValueError("expired or future timestamp")
    return snapshot


def _usage_snapshot(data: dict[str, Any], observed: datetime) -> QuotaSnapshot:
    windows = []
    for key, kind in _WINDOWS:
        if data.get(key) is None:
            continue
        window = as_dict(data[key])
        used = window.get("used_percentage")
        reset = epoch_to_datetime(window.get("resets_at"))
        if (
            not isinstance(used, int | float)
            or isinstance(used, bool)
            or not 0 <= used <= 100
            or reset is None
            or reset <= observed
        ):
            raise ValueError(f"invalid {key} window")
        windows.append(QuotaWindow(kind=kind, used_fraction=used / 100, resets_at=reset))
    if not windows:
        raise ValueError("missing rate_limits")
    return QuotaSnapshot(
        provider="claude-code",
        pool=POOL,
        windows=tuple(windows),
        observed_at=observed,
        source="usage_file",
    )


def write_usage(path: Path, limits: dict[str, Any]) -> str:
    """Publish only the two public windows. Concurrent writers never share a temp file.

    Every open Claude session draws a status line, an idle one with the numbers of its last
    answer. Use only grows until a window resets, so the higher value of a window stays."""
    path = usage_path(path)
    now = datetime.now(UTC)
    _usage_snapshot(limits, now)
    try:
        before = as_dict(json.loads(path.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError, RecursionError):
        before = {}
    data: dict[str, Any] = {"updated_at": now.timestamp()}
    parts = []
    for key, kind in _WINDOWS:
        window = as_dict(limits.get(key))
        if window:
            old, used = as_dict(before.get(key)), window["used_percentage"]
            known = old.get("used_percentage")
            if old.get("resets_at") == window["resets_at"] and isinstance(known, int | float):
                used = min(100, max(used, known))
            data[key] = {"used_percentage": used, "resets_at": window["resets_at"]}
            parts.append(f"{kind} {used:.0f}%")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(json.dumps(data).encode("utf-8"))
            stream.close()
            for attempt in range(5):
                try:
                    temp.replace(path)
                    break
                except PermissionError:  # Windows reader still holds the previous file open
                    if attempt == 4:
                        raise
                    time.sleep(0.01)
        finally:
            temp.unlink(missing_ok=True)
    return "Claude " + " · ".join(parts)


def quota_from_rate_info(info: dict[str, Any]) -> QuotaSnapshot:
    """``rate_limit_info.unifiedWindows`` → snapshot; a missing window stays *unknown*."""
    windows = info.get("unifiedWindows")
    unified = windows if isinstance(windows, dict) else {}
    parsed = []
    for key, kind in _WINDOWS:
        window = unified.get(key)
        if isinstance(window, dict):
            parsed.append(
                QuotaWindow(
                    kind=kind,
                    used_fraction=clamp_fraction(window.get("utilization")),
                    resets_at=epoch_to_datetime(window.get("resetsAt")),
                )
            )
        else:
            parsed.append(QuotaWindow(kind=kind))
    return QuotaSnapshot(
        provider="claude-code", pool=POOL, windows=tuple(parsed), source="rate_limit_event"
    )


__all__ = ["POOL", "ClaudeCode", "ProviderError", "quota_from_rate_info"]
