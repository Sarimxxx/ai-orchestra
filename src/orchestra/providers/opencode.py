"""OpenCode (``opencode``) as a whole agent, part 1: free OpenCode Zen models, read-only.

Verified on opencode 1.19.6 — OpenCode **V1**; the V2 docs (``permissions`` lists,
``policies``) are for ``opencode2`` and a V2 key aborts V1 (2026-12-16):

* ``opencode run --format json -m <provider/model>`` with the prompt on stdin and no
  message argument runs one turn. Events: ``step_start``, ``tool_use``, ``text``
  (``part.text``), ``step_finish`` (``part.reason`` ``tool-calls``/``stop``,
  ``part.tokens``) and ``{"type": "error", "error": {"name", "data": {"message"}}}``.
* A hostile repository is real code execution: ``.opencode/plugins/*.js`` ran at startup
  and a project ``opencode.json`` unlocked writes and shell. Defences, each ablated live:
  ``OPENCODE_DISABLE_PROJECT_CONFIG=1`` and ``--pure`` each stop repo plugins (both are
  used), and the inline ``OPENCODE_CONFIG_CONTENT`` below beats project config and makes
  the run read-only (without it ``run`` allows every tool). Re-verified by
  ``orchestra doctor --deep``.
* ``opencode models`` lists OpenCode Zen models (``opencode/*``) with no login at all.
* Credentials live in ``~/.local/share/opencode/auth.json``, a plain file: never read.
* Writing is not wired yet, so workspace-write requests are refused.
* Only ``opencode/*-free`` models run unless the user file lists more in
  ``[providers.opencode] allowed_models``: a repository's role spec must never reach a
  paid key kept in OpenCode's store.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import ClassVar

from orchestra.core.models import QuotaSnapshot
from orchestra.core.process import ProcessResult
from orchestra.providers.base import (
    AuthStatus,
    ErrorKind,
    ModelInfo,
    Provider,
    ProviderError,
    TaskRequest,
    TaskResult,
    as_dict,
    as_str,
    classify_failure,
    iter_json_lines,
)

ZEN_POOL = "opencode-zen"
FREE_MODEL = "opencode/deepseek-v4.1-flash-free"
#: V1 config passed inline; it outranks every config file the run can find.
READ_ONLY_CONFIG = json.dumps(
    {
        "autoupdate": False,
        "permission": {
            "edit": "deny",
            "bash": "deny",
            "webfetch": "deny",
            "external_directory": "deny",
        },
        "tools": {
            "write": False,
            "edit": False,
            "patch": False,
            "bash": False,
            "webfetch": False,
            "task": False,
        },
    },
    separators=(",", ":"),
)


class OpenCode(Provider):
    name: ClassVar = "opencode"
    binary: ClassVar = "opencode"
    label: ClassVar = "OpenCode"
    direct_quota: ClassVar = False
    probe_model: ClassVar = FREE_MODEL
    default_model: ClassVar = FREE_MODEL
    vendor: ClassVar = "opencode"
    overage_hint: ClassVar = "use only free models or keys with billing off (OpenCode Zen: *-free)"

    @classmethod
    def pool_of_model(cls, model: str | None) -> str:
        provider = (model or FREE_MODEL).partition("/")[0]
        return ZEN_POOL if provider == "opencode" else f"opencode-{provider}"

    def extra_env(self) -> dict[str, str]:
        return {
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
            "OPENCODE_CONFIG_CONTENT": READ_ONLY_CONFIG,
        }

    def is_allowed(self, model_id: str) -> bool:
        wanted = model_id.lower()
        return is_zen_free(wanted) or wanted in (m.lower() for m in self.settings.allowed_models)

    async def auth_status(self) -> AuthStatus:
        # OpenCode Zen's free models need no login; keys for other providers (step B.4)
        # stay in OpenCode's own store, which is never read.
        only_free = all(is_zen_free(m.lower()) for m in self.settings.allowed_models)
        return AuthStatus(
            signed_in=True,
            subscription=True,
            method="none needed (OpenCode Zen free models)",
            plan="free" if only_free else None,
            plan_name="zen-free" if only_free else "",
        )

    async def catalog(self) -> list[ModelInfo]:
        result = await self.call(["models"], timeout_s=120)
        if not result.ok:
            raise ProviderError(classify_failure(result.stderr_text), result.stderr_text[:500])
        return [
            model
            for model in parse_models(result.stdout_text)
            if self.is_allowed(model.id) and not self.is_blocked(model.id)
        ]

    async def quota(self) -> list[QuotaSnapshot]:
        return []

    def check_policy(self, request: TaskRequest) -> None:
        super().check_policy(request)
        model = request.model or self.default_model or FREE_MODEL
        if not self.is_allowed(model):
            raise ProviderError(
                "policy",
                f"OpenCode: model {model!r} is not a free Zen model; list it in "
                "[providers.opencode] allowed_models of your user config to allow it",
            )
        if request.access != "read-only":
            raise ProviderError("policy", "OpenCode: write access is not wired yet")
        if request.json_schema is not None:
            raise ProviderError("policy", "OpenCode cannot enforce a JSON schema")

    def build_run(self, request: TaskRequest, scratch: Path) -> tuple[list[str], bytes]:
        model = request.model or self.default_model or FREE_MODEL
        args = ["run", "--pure", "--format", "json", "-m", model]
        if request.effort:
            args += ["--variant", request.effort]
        return args, request.prompt.encode("utf-8")

    def parse_run(self, result: ProcessResult, request: TaskRequest) -> TaskResult:
        if result.killed:
            return self.timeout_result(result, request)
        model = request.model or self.default_model
        step_text: list[str] = []
        final: list[str] | None = None
        tokens = {"input": 0, "output": 0}
        error_message = ""
        for event in iter_json_lines(result.stdout_text):
            kind = event.get("type")
            part = as_dict(event.get("part"))
            if kind == "step_start":
                step_text = []
            elif kind == "text":
                step_text.append(as_str(part.get("text")))
            elif kind == "step_finish":
                used = as_dict(part.get("tokens"))
                tokens["input"] += _int(used.get("input"))
                tokens["output"] += _int(used.get("output"))
                if part.get("reason") == "stop":
                    final = step_text
            elif kind == "error":
                error = as_dict(event.get("error"))
                data = as_dict(error.get("data"))
                error_message = as_str(data.get("message")) or as_str(error.get("name"))
        text = "".join(final or [])
        if result.returncode != 0 or error_message or final is None:
            message = error_message or result.stderr_text.strip()
            failure: ErrorKind = classify_failure(message) if message else "invalid-output"
            return TaskResult(
                provider=self.name,
                ok=False,
                text=text,
                model=model,
                error=failure,
                error_message=(message or "no final step in opencode output")[:2000],
                duration_s=result.duration_s,
                usage=tokens,
            )
        return TaskResult(
            provider=self.name,
            ok=True,
            text=text,
            model=model,
            duration_s=result.duration_s,
            usage=tokens,
        )


def is_zen_free(model_id: str) -> bool:
    """An OpenCode Zen model offered at no cost (``opencode/<name>-free``)."""
    provider, _, name = model_id.partition("/")
    return provider == "opencode" and name.endswith("-free")


def _int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0
    return int(value)


def parse_models(text: str) -> list[ModelInfo]:
    """``opencode models`` prints one ``provider/model`` per line."""
    models = []
    for line in text.splitlines():
        model_id = line.strip()
        if "/" not in model_id or " " in model_id:
            continue
        models.append(
            ModelInfo(
                id=model_id,
                family=model_id.partition("/")[2],
                label=model_id,
                pool=OpenCode.pool_of_model(model_id),
            )
        )
    return models
