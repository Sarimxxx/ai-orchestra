"""OpenAI Codex CLI (``codex``) on a ChatGPT plan.

Verified on codex-cli 0.177.4 (2026-12-13):

* ``codex exec --json`` streams ``thread.started`` / ``item.completed`` (``agent_message``)
  / ``turn.completed`` (usage) / ``turn.failed`` / ``error`` events; prompt via ``-`` on stdin.
* Quota without spending any: ``codex app-server`` JSON-RPC ``account/rateLimits/read``.
  Windows are classified by ``windowDurationMins`` (300 / 10080), never by name — on some
  plans ``primary`` is the weekly window. The server exits on stdin EOF, so it is driven
  through a :class:`~orchestra.core.process.ProcessSession`.
* ``codex login status`` prints "Logged in using ChatGPT" on stderr, without the plan;
  ``account/rateLimits/read`` carries it as ``rateLimits.planType`` (``team`` on
  Business; re-checked 2026-12-16).
* app-server schema of 0.178.0: ``ordinaryUsageAllowed: false`` or a
  ``rateLimitReachedType`` means included usage is gone regardless of the percentages
  (``free``/``go`` plans covered by synthetic fixtures only).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar

from orchestra import __version__
from orchestra.core.config import PlanKind
from orchestra.core.models import QuotaSnapshot, QuotaWindow, WindowKind
from orchestra.core.process import ProcessResult, ProcessSession, ProcessSpec
from orchestra.core.progress import describe_tool, short_path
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

POOL = "codex"
_RPC_TIMEOUT_S = 60.0


class Codex(Provider):
    name: ClassVar = "codex"
    binary: ClassVar = "codex"
    label: ClassVar = "Codex"
    direct_quota: ClassVar = True
    workspace_write: ClassVar = True
    probe_model: ClassVar = "gpt-6-luna"
    probe_effort: ClassVar = "low"
    default_model: ClassVar = "gpt-6.2-sol"
    default_effort: ClassVar = "medium"
    vendor: ClassVar = "openai"
    aliases: ClassVar = ("openai",)
    overage_hint: ClassVar = "keep ChatGPT Business credits / spending controls off for Codex"
    install_hint: ClassVar = "npm install -g @openai/codex"
    login_hint: ClassVar = "codex login   (Sign in with ChatGPT, not an API key)"

    def extra_env(self) -> dict[str, str]:
        extra = {"CODEX_MANAGED_BY_NPM": "1"}
        root = self.executable().package_root
        if root is not None:
            extra["CODEX_MANAGED_PACKAGE_ROOT"] = str(root)
        return extra

    _plan_name: str | None = None

    async def auth_status(self) -> AuthStatus:
        result = await self.call(["login", "status"], timeout_s=60)
        text = f"{result.stdout_text}\n{result.stderr_text}".strip()
        signed_in = result.ok and "logged in" in text.lower()
        chatgpt = "chatgpt" in text.lower()
        name = ""
        if signed_in and chatgpt and self._plan_name is not None:
            name = self._plan_name
        elif signed_in and chatgpt:
            # `login status` names no plan; the zero-cost rate-limit read does.
            try:
                limits = as_dict((await self.rpc_rate_limits()).get("rateLimits"))
                name = as_str(limits.get("planType"))
            except ProviderError:
                name = ""
        plan: PlanKind | None = None
        if signed_in:
            plan = plan_kind(name) if chatgpt else "key"
        return AuthStatus(
            signed_in=signed_in,
            subscription=signed_in and chatgpt,
            method="chatgpt" if chatgpt else ("api-key" if signed_in else "none"),
            detail="" if signed_in else text[:200],
            plan=plan,
            plan_name=name,
        )

    async def catalog(self) -> list[ModelInfo]:
        result = await self.call(["debug", "models"], timeout_s=120)
        return parse_catalog(result.stdout_text)

    async def quota(self) -> list[QuotaSnapshot]:
        response = await self.rpc_rate_limits()
        return [quota_from_rate_limits(response)]

    async def quota_report(self) -> tuple[list[QuotaSnapshot], list[str]]:
        response = await self.rpc_rate_limits()
        limits = as_dict(response.get("rateLimits"))
        credit_info = limits.get("credits")
        warnings = overage_warnings(response)
        if "credits" not in limits or (
            credit_info is not None
            and not all(
                isinstance(as_dict(credit_info).get(key), bool)
                for key in ("hasCredits", "unlimited")
            )
        ):
            warnings.append("could not read Codex credits")
        return [quota_from_rate_limits(response)], warnings

    async def rpc_rate_limits(self) -> dict[str, Any]:
        self._plan_name = ""
        spec = ProcessSpec(argv=self.executable().argv("app-server"), env=self.child_env())
        async with ProcessSession(spec) as session:
            await _rpc(
                session,
                1,
                "initialize",
                {"clientInfo": {"name": "ai-orchestra", "version": __version__}},
            )
            response = await _rpc(session, 2, "account/rateLimits/read", None)
            self._plan_name = as_str(as_dict(response.get("rateLimits")).get("planType"))
            return response

    def build_run(self, request: TaskRequest, scratch: Path) -> tuple[list[str], bytes]:
        sandbox = "read-only" if request.access == "read-only" else "workspace-write"
        args = [
            "exec",
            "--json",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            sandbox,
            "-m",
            request.model or self.default_model,
        ]
        if request.effort:
            args += ["-c", f'model_reasoning_effort="{request.effort}"']
        if request.json_schema is not None:
            schema_file = scratch / "output-schema.json"
            schema_file.write_text(json.dumps(request.json_schema), encoding="utf-8")
            args += ["--output-schema", str(schema_file)]
        args.append("-")
        return args, request.prompt.encode("utf-8")

    def progress_text(self, event: Mapping[str, Any], cwd: Path) -> str | None:
        """Commands, MCP calls and searches when they start; file edits when applied."""
        item = as_dict(event.get("item"))
        item_type = item.get("type")
        if event.get("type") == "item.completed" and item_type == "file_change":
            changes = item.get("changes")
            paths = [
                short_path(as_str(change.get("path")), cwd)
                for change in (changes if isinstance(changes, list) else [])
                if isinstance(change, dict) and as_str(change.get("path"))
            ]
            return f"edit {', '.join(paths)}" if paths else None
        if event.get("type") != "item.started":
            return None
        if item_type == "command_execution":
            # codex doubles the backslashes in the command it reports: ``.\\x`` for ``.\x``
            command = as_str(item.get("command")).replace("\\\\", "\\")
            return describe_tool("run", {"command": command}, cwd)
        if item_type == "mcp_tool_call":
            parts = (as_str(item.get("server")), as_str(item.get("tool")))
            return describe_tool(".".join(p for p in parts if p), item.get("arguments"), cwd)
        if item_type == "web_search":
            return describe_tool("search", {"query": item.get("query")}, cwd)
        return None

    def parse_run(self, result: ProcessResult, request: TaskRequest) -> TaskResult:
        if result.killed:
            return self.timeout_result(result, request)
        text: str | None = None
        errors: list[str] = []
        tokens: dict[str, int] = {}
        for event in iter_json_lines(result.stdout_text):
            kind = event.get("type")
            item = event.get("item")
            if kind == "item.completed" and isinstance(item, dict):
                if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                    text = item["text"]
            elif kind == "turn.completed" and isinstance(event.get("usage"), dict):
                usage = event["usage"]
                tokens = {
                    "input": int(usage.get("input_tokens", 0) or 0),
                    "output": int(usage.get("output_tokens", 0) or 0),
                }
            elif kind == "turn.failed":
                error = event.get("error")
                errors.append(str(error.get("message") if isinstance(error, dict) else error))
            elif kind == "error":
                errors.append(str(event.get("message", "error")))
        model = request.model or self.default_model
        if errors or not result.ok or text is None:
            detail = "; ".join(errors) or result.stderr_text.strip() or "no agent message"
            kind_ = (
                classify_failure(detail)
                if (errors or result.stderr_text.strip())
                else ("invalid-output")
            )
            return TaskResult(
                provider=self.name,
                ok=False,
                text=text or "",
                model=model,
                error=kind_,
                error_message=detail[-2000:],
                duration_s=result.duration_s,
                usage=tokens,
            )
        structured = _json_object(text) if request.json_schema is not None else None
        return TaskResult(
            provider=self.name,
            ok=True,
            structured=structured,
            text=text,
            model=model,
            duration_s=result.duration_s,
            usage=tokens,
        )


async def _rpc(
    session: ProcessSession, request_id: int, method: str, params: Any
) -> dict[str, Any]:
    message = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
    await session.send_line(json.dumps(message).encode("utf-8"))
    try:
        # one limit for the reply: notifications in between must not start it anew
        async with asyncio.timeout(_RPC_TIMEOUT_S):
            return await _reply(session, request_id, method)
    except TimeoutError as exc:
        raise ProviderError("timeout", f"codex app-server: no reply to {method}") from exc


async def _reply(session: ProcessSession, request_id: int, method: str) -> dict[str, Any]:
    while True:
        line = await session.read_line(_RPC_TIMEOUT_S)
        if not line:
            stderr = session.stderr_text.strip()
            raise ProviderError(
                classify_failure(stderr) if stderr else "failed",
                f"codex app-server exited before replying to {method}: {stderr}",
            )
        try:
            reply = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(reply, dict) or reply.get("id") != request_id:
            continue  # notifications and unrelated messages
        if "error" in reply:
            error = reply["error"]
            text = str(error.get("message") if isinstance(error, dict) else error)
            raise ProviderError(classify_failure(text), f"codex {method}: {text}")
        result = reply.get("result")
        return result if isinstance(result, dict) else {}


def _json_object(text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _window_kind(minutes: object) -> WindowKind:
    if minutes == 300:
        return "5h"
    if minutes == 10080:
        return "weekly"
    return "other"


def quota_from_rate_limits(response: dict[str, Any]) -> QuotaSnapshot:
    """``account/rateLimits/read`` result → snapshot of the ``codex`` limit."""
    by_id = response.get("rateLimitsByLimitId")
    limits = by_id.get("codex") if isinstance(by_id, dict) else None
    if not isinstance(limits, dict):
        limits = as_dict(response.get("rateLimits"))
    windows = []
    for key in ("primary", "secondary"):
        window = limits.get(key)
        if isinstance(window, dict):
            used = window.get("usedPercent")
            windows.append(
                QuotaWindow(
                    kind=_window_kind(window.get("windowDurationMins")),
                    used_fraction=clamp_fraction(
                        used / 100
                        if isinstance(used, int | float) and not isinstance(used, bool)
                        else None
                    ),
                    resets_at=epoch_to_datetime(window.get("resetsAt")),
                )
            )
    windows.sort(key=lambda w: {"5h": 0, "weekly": 1}.get(w.kind, 2))
    if _included_usage_exhausted(response, limits):
        # The backend says no: "clients must not infer recovery from percentages or reset
        # times" (app-server schema), so every window counts as full until the next read.
        windows = [w.model_copy(update={"used_fraction": 1.0}) for w in windows] or [
            QuotaWindow(kind="other", used_fraction=1.0)
        ]
    return QuotaSnapshot(
        provider="codex", pool=POOL, windows=tuple(windows), source="account/rateLimits/read"
    )


def _included_usage_exhausted(response: dict[str, Any], limits: dict[str, Any]) -> bool:
    """``ordinaryUsageAllowed: false`` or a ``rateLimitReachedType`` (free plans hit this)."""
    return response.get("ordinaryUsageAllowed") is False or bool(limits.get("rateLimitReachedType"))


def overage_warnings(response: dict[str, Any]) -> list[str]:
    """Signals that paid credits could be spent once the included quota runs out. (A
    reached spend control is no such sign: it stops spending, so it is not listed.)"""
    limits = as_dict(response.get("rateLimits"))
    credit_info = as_dict(limits.get("credits"))
    if credit_info.get("hasCredits") or credit_info.get("unlimited"):
        return ["Codex workspace has purchasable credits enabled (paid overflow)"]
    return []


def parse_catalog(text: str) -> list[ModelInfo]:
    start = text.find("{")
    if start < 0:
        raise ProviderError("invalid-output", "codex debug models: no JSON in output")
    try:
        data = json.loads(text[start:])
    except json.JSONDecodeError as exc:
        raise ProviderError("invalid-output", f"codex debug models: {exc}") from exc
    models = []
    for entry in data.get("models", []):
        if not isinstance(entry, dict) or entry.get("visibility") != "list":
            continue
        slug = str(entry.get("slug", ""))
        efforts = tuple(
            str(level.get("effort"))
            for level in entry.get("supported_reasoning_levels", [])
            if isinstance(level, dict) and level.get("effort")
        )
        models.append(
            ModelInfo(
                id=slug,
                family=slug,
                label=str(entry.get("display_name") or slug),
                efforts=efforts,
                default_effort=entry.get("default_reasoning_level"),
                pool=POOL,
            )
        )
    return models
