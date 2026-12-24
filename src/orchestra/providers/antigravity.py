"""Google Antigravity CLI (``agy``) on a Google AI plan.

Verified on agy 1.5.30 (2026-12-13):

* ``-p`` takes the prompt as its value and ignores stdin, so runs use
  ``--input-format stream-json --output-format stream-json`` with one
  ``{"event":"user","message":{"content":...}}`` line on stdin, then EOF.
* ``agy usage --json`` costs no tokens: ``command.data.groups[].buckets[]`` with
  ``window`` (``5h``/``weekly``), ``remaining_fraction`` and ``reset_time``.
* ``agy models`` prints ``slug<TAB>label``; the effort is part of the slug. Re-checked on
  agy 1.6.1 (2026-12-22): ``gemini-helium-{low,medium,high,xhigh}`` is new (no ``4`` in
  the slug), ``gemini-pro-orchestrator-argon`` is gone.
* ``agy login --status`` prints ``Signed in as <account> (Google OAuth).``; the account
  is never stored. Neither it nor ``agy usage`` names the plan (2026-12-16), so the plan
  comes from ``[providers.antigravity] plan`` or stays unknown.
* ``agy -p "/credits" --output-format json`` is a headless report (agy 1.5.31+, no model
  turn, re-checked on 1.6.1): ``command.data.remaining_credits``. Google AI credits can
  pay for usage beyond the plan, so a positive balance is a paid-overflow warning.
* Read-only needs explicit ``permissions.deny`` rules (see ``READ_ONLY_SETTINGS``; the
  canary passed again on 1.6.1).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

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
    iter_json_lines,
)

_EFFORT_SUFFIX = re.compile(r"-(low|medium|high|xhigh)$")
_LOGIN = re.compile(r"Signed in as .+? \((?P<method>[^)]+)\)", re.IGNORECASE)
#: Read-only recipe. ``toolPermission: request-review`` is NOT enough: in print mode agy
#: wrote files anyway (canary, 2026-12-13). Deny rules apply in every mode; with these the
#: agent still reads files but every file write and shell command is refused. Re-verified
#: by ``orchestra doctor --deep``.
READ_ONLY_SETTINGS = json.dumps(
    {"permissions": {"deny": ["write_file(*)", "command(regex:.*)"]}},
    separators=(",", ":"),
)
#: agy ends its turn, with no answer, at the first refused action; a user's plugin (e.g.
#: one whose rule says to use its MCP tools) made every read-only plan fail that way
#: (live smoke, 2026-12-17). Told up front, it keeps to the tools it may use.
READ_ONLY_NOTE = (
    "This task is read-only: use only the tools that read, list and search files. Do not "
    "call MCP tools and do not run shell commands: they are refused and would end the task."
)
#: Writers may run commands, but only in agy's sandbox, which cannot start the project's Python
#: ("Access is denied"). The agent then retries outside of it, that is refused, and the turn is
#: over: a worker that ran the tests before its first edit had changed nothing (live, 2026-12-24).
WRITE_NOTE = (
    "Make all your edits first, with your file-editing tools. Run a command only after them, and "
    "each command once. Commands run in a sandbox: if one fails with 'Access is denied', do not "
    "run it again and do not ask to run it outside the sandbox, because a refusal ends the task "
    "at once. That is no problem: the checks are run for you afterwards."
)
WRITE_SETTINGS = json.dumps({"toolPermission": "proceed-in-sandbox"}, separators=(",", ":"))
THIRD_PARTY_POOL = "Claude and GPT models"
_CREDITS_TIMEOUT = "30s"
GEMINI_POOL = "Gemini Models"


class Antigravity(Provider):
    name: ClassVar = "antigravity"
    binary: ClassVar = "agy"
    label: ClassVar = "Antigravity"
    direct_quota: ClassVar = True
    workspace_write: ClassVar = True
    quota_pools: ClassVar = (GEMINI_POOL, THIRD_PARTY_POOL)
    probe_model: ClassVar = "gemini-4-hydrogen-low"
    default_model: ClassVar = "gemini-4-neon-medium"
    vendor: ClassVar = "google"
    aliases: ClassVar = ("agy", "gemini")
    overage_hint: ClassVar = "keep Google AI credits off for Antigravity overage"
    install_hint: ClassVar = "installer from https://antigravity.google"
    login_hint: ClassVar = "agy login   (your Google account)"

    @classmethod
    def pool_of_model(cls, model: str | None) -> str:
        return pool_for(model or "")

    def extra_env(self) -> dict[str, str]:
        return {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"}

    async def auth_status(self) -> AuthStatus:
        result = await self.call(["login", "--status"], timeout_s=60)
        match = _LOGIN.search(result.stdout_text + result.stderr_text)
        if not match:
            return AuthStatus(
                signed_in=False,
                subscription=False,
                method="none",
                detail="agy reports no signed-in account",
            )
        method = match.group("method")
        return AuthStatus(
            signed_in=True, subscription=method.lower() == "google oauth", method=method
        )

    async def catalog(self) -> list[ModelInfo]:
        result = await self.call(["models"], timeout_s=120)
        if not result.ok:
            raise ProviderError(classify_failure(result.stderr_text), result.stderr_text[:500])
        return [
            model for model in parse_models(result.stdout_text) if not self.is_blocked(model.id)
        ]

    async def quota(self) -> list[QuotaSnapshot]:
        result = await self.call(["usage", "--json"], timeout_s=120)
        try:
            data = json.loads(result.stdout_text)
        except json.JSONDecodeError as exc:
            message = result.stderr_text.strip() or result.stdout_text.strip()
            raise ProviderError(
                classify_failure(message) if message else "invalid-output",
                f"agy usage --json: {message[:500] or exc}",
            ) from exc
        return parse_usage(data)

    async def quota_report(self) -> tuple[list[QuotaSnapshot], list[str]]:
        snapshots = await self.quota()
        return snapshots, await self.credit_warnings()

    async def credit_warnings(self) -> list[str]:
        # A fixed slash command, not a user prompt. Should a future agy treat it as a
        # prompt, the read-only rules and the print timeout keep that turn harmless.
        result = await self.call(
            [
                "-p",
                "/credits",
                "--output-format",
                "json",
                "--settings",
                READ_ONLY_SETTINGS,
                "--print-timeout",
                _CREDITS_TIMEOUT,
            ],
            timeout_s=60,
        )
        return credit_warnings(result.stdout_text)

    def model_slug(self, request: TaskRequest) -> str:
        model = request.model or self.default_model
        if request.effort and not _EFFORT_SUFFIX.search(model):
            return f"{model}-{request.effort}"
        return model

    def build_run(self, request: TaskRequest, scratch: Path) -> tuple[list[str], bytes]:
        args = [
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--model",
            self.model_slug(request),
        ]
        if request.json_schema is not None:
            args += ["--json-schema", json.dumps(request.json_schema, separators=(",", ":"))]
        if request.access == "read-only":
            args += ["--settings", READ_ONLY_SETTINGS, "--sandbox"]
        else:
            # Without this, the agent's first shell command (often a file listing) needs an
            # approval nobody can give in print mode; agy then gives up with an empty
            # "SUCCESS" (live, 2026-12-13). Commands run inside the terminal sandbox.
            args += ["--mode", "accept-edits", "--sandbox", "--settings", WRITE_SETTINGS]
        prompt = request.prompt
        note = READ_ONLY_NOTE if request.access == "read-only" else WRITE_NOTE
        prompt = f"{note}\n\n{prompt}"
        message = {"event": "user", "message": {"content": prompt}}
        return args, (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")

    def progress_text(self, event: Mapping[str, Any], cwd: Path) -> str | None:
        """``step_update`` of ``step_type: tool``: shown when it starts and if it fails."""
        if event.get("event") != "step_update":
            return None
        step = as_dict(event.get("step_update"))
        if step.get("step_type") != "tool":
            return None
        info = as_dict(step.get("tool_info"))
        text = describe_tool(info.get("name") or step.get("tool_name"), info.get("parameters"), cwd)
        state = step.get("state")
        if state == "ACTIVE":
            return text
        if state == "ERROR" and text:
            return f"{text} (failed)"
        return None

    def parse_run(self, result: ProcessResult, request: TaskRequest) -> TaskResult:
        if result.killed:
            return self.timeout_result(result, request)
        model = self.model_slug(request)
        final: dict[str, Any] | None = None
        for event in iter_json_lines(result.stdout_text):
            kind = event.get("event")
            if kind == "result" and isinstance(event.get("result"), dict):
                final = event["result"]
            elif kind == "init" and isinstance(event.get("init"), dict):
                model = str(event["init"].get("model") or model)
        if final is None:
            message = result.stderr_text.strip()
            return TaskResult(
                provider=self.name,
                ok=False,
                text="",
                model=model,
                error=classify_failure(message) if message else "invalid-output",
                error_message=message[:2000] or "no result event in agy output",
                duration_s=result.duration_s,
            )
        usage = as_dict(final.get("usage"))
        tokens = {
            "input": int(usage.get("input_tokens", 0) or 0),
            "output": int(usage.get("output_tokens", 0) or 0),
        }
        text = as_str(final.get("response"))
        denied = final.get("denied_actions")
        warnings: tuple[str, ...] = ()
        if isinstance(denied, list) and denied:
            names = ", ".join(str(as_dict(item).get("action", "?")) for item in denied)
            warnings = (f"agy was denied: {names}",)
            # A writer's edits may still be on disk, and tests (not the agent's
            # words) decide success, so a denial only fails read-only requests.
            if not text.strip() and request.access == "read-only":
                return TaskResult(
                    provider=self.name,
                    ok=False,
                    text="",
                    model=model,
                    error="denied",
                    error_message=f"agy stopped after denied actions: {names}",
                    duration_s=result.duration_s,
                    usage=tokens,
                    warnings=warnings,
                )
        if final.get("status") != "SUCCESS":
            detail = str(final.get("error") or final.get("status") or "agy error")
            return TaskResult(
                provider=self.name,
                ok=False,
                text=text,
                model=model,
                error=classify_failure(detail),
                error_message=detail[:2000],
                duration_s=result.duration_s,
                usage=tokens,
            )
        structured = final.get("structured_output")
        return TaskResult(
            provider=self.name,
            ok=True,
            structured=structured if isinstance(structured, dict) else None,
            warnings=warnings,
            text=text,
            model=model,
            duration_s=result.duration_s,
            usage=tokens,
        )


def pool_for(slug: str) -> str:
    return THIRD_PARTY_POOL if slug.startswith(("claude", "gpt")) else GEMINI_POOL


def parse_models(text: str) -> list[ModelInfo]:
    models = []
    for line in text.splitlines():
        if "\t" not in line:
            continue
        slug, label = (part.strip() for part in line.split("\t", 1))
        if not slug:
            continue
        match = _EFFORT_SUFFIX.search(slug)
        models.append(
            ModelInfo(
                id=slug,
                family=slug[: match.start()] if match else slug,
                label=label or slug,
                efforts=(match.group(1),) if match else (),
                pool=pool_for(slug),
            )
        )
    return models


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _window_kind(value: object) -> WindowKind:
    return value if value in ("5h", "weekly") else "other"


def credit_warnings(text: str) -> list[str]:
    """``agy -p "/credits" --output-format json`` → paid-overflow warnings."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    command = as_dict(data.get("command")) if isinstance(data, dict) else {}
    if command.get("name") != "credits":
        return ["could not read Google AI credits; check them in Antigravity (/credits)"]
    remaining = as_dict(command.get("data")).get("remaining_credits")
    if not isinstance(remaining, int | float) or isinstance(remaining, bool) or not remaining >= 0:
        return ["could not read Google AI credits; check them in Antigravity (/credits)"]
    if remaining > 0:
        return [
            f"Google AI credits available ({remaining:g}): Antigravity can spend them "
            "beyond the plan quota (paid overflow)"
        ]
    return []


def parse_usage(data: dict[str, Any]) -> list[QuotaSnapshot]:
    """``agy usage --json`` → one snapshot per quota group (pool)."""
    if data.get("status") not in (None, "SUCCESS"):
        message = str(data.get("error") or data.get("status"))
        raise ProviderError(classify_failure(message), f"agy usage: {message}")
    command = as_dict(data.get("command"))
    payload = as_dict(command.get("data"))
    snapshots = []
    groups = payload.get("groups")
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict) or not group.get("name"):
            continue
        windows = []
        for bucket in group.get("buckets") or []:
            if not isinstance(bucket, dict):
                continue
            remaining = clamp_fraction(bucket.get("remaining_fraction"))
            windows.append(
                QuotaWindow(
                    kind=_window_kind(bucket.get("window")),
                    used_fraction=None if remaining is None else round(1.0 - remaining, 6),
                    resets_at=_parse_time(bucket.get("reset_time")),
                )
            )
        windows.sort(key=lambda w: {"5h": 0, "weekly": 1}.get(w.kind, 2))
        snapshots.append(
            QuotaSnapshot(
                provider="antigravity",
                pool=str(group["name"]),
                windows=tuple(windows),
                source="agy usage --json",
            )
        )
    if not snapshots:
        raise ProviderError("invalid-output", "agy usage --json: no quota groups in output")
    return snapshots
