"""GitHub Copilot CLI (``copilot``) on a Copilot plan (Free included).

Verified on copilot 1.0.127 with Copilot Free (2026-12-16):

* The prompt piped on stdin **without** ``-p`` runs one non-interactive turn and exits;
  ``-p`` would put it in argv, and stdin is ignored when ``-p`` is given.
* ``--output-format json`` writes JSONL: ``assistant.message`` (``content``, ``model``,
  ``toolRequests``, ``outputTokens``), ``tool.execution_complete`` (``success``,
  ``error.code == "denied"``), ``session.usage_checkpoint`` (``totalNanoAiu``,
  ``totalPremiumRequests``) and a final ``{"type": "result", "exitCode": …}``.
* Read-only: ``--available-tools`` leaves the model only ``view``, ``rg``, ``glob`` and
  ``lexical_code_search`` (no subagents, skills, SQL, web or MCP tools), backed by
  ``--deny-tool`` for ``shell``, ``write``, ``url`` and ``memory`` (deny wins over every
  allow) and ``--disable-builtin-mcps``. Live, both layers held: with deny rules alone the
  model tried ``powershell`` and ``apply_patch`` and was refused; with the allowlist it
  saw only the four tools. Re-verified by ``orchestra doctor --deep``.
* Repository hooks (``.github/hooks``, ``.github/copilot/settings.json``,
  ``.claude/settings.json``), plugins and workspace MCP load only in a folder the user
  trusted; we never pass ``--trust-folder``, and an untrusted run warns
  ``folder_not_trusted``. A folder the user trusted in Copilot itself stays trusted, so
  never trust a folder you only want reviewed.
* Without an active Copilot plan the run fails with "Access denied by policy settings"
  on stderr, exit 1, and spends nothing.
* There is no login-status, model-list or quota command; usage limits and the plan's
  budget surface only as error messages (``copilot help limits``).
* Workspace-write uses scoped permission rules (live write canary passed, 2026-12-23).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar

from orchestra.core.models import QuotaSnapshot
from orchestra.core.process import ProcessResult
from orchestra.core.progress import describe_tool
from orchestra.providers.base import (
    GIT_NAMES,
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
from orchestra.providers.manual import relay_prompt

POOL = "copilot"
AUTO_MODEL = "auto"
#: The only tools a read-only run offers the model (names from copilot 1.0.127).
READ_ONLY_TOOLS = ("view", "rg", "glob", "lexical_code_search")
#: Tool kinds denied as well, in case a tool above ever gains a side effect.
READ_ONLY_DENY = ("shell", "write", "url", "memory")
#: git's own files, in the workspace and in repositories below it. Case does not matter (live).
GIT_PLACES = tuple(
    place.format(name) for name in GIT_NAMES for place in ("{}", "{}/**", "**/{}", "**/{}/**")
)
WRITE_TOOLS = (*READ_ONLY_TOOLS, "apply_patch", "create", "edit")
_ALWAYS = (
    "--output-format",
    "json",
    # Otherwise the CLI may run a newer build it downloaded itself (unmodified binaries).
    "--no-auto-update",
    "--no-ask-user",
    # The built-in GitHub MCP server can act on GitHub (issues, PRs) on paid plans.
    "--disable-builtin-mcps",
)
_QUOTA_TEXT = re.compile(
    r"hit (?:the|your)(?: session)? rate limit|reached your weekly rate limit|"
    r"too many requests|100% used",
    re.IGNORECASE,
)
_PLAN_TEXT = re.compile(r"access denied by policy settings", re.IGNORECASE)
_DENIED_PREFIX = "Permission to run this tool was denied"


def classify(text: str) -> ErrorKind:
    """Copilot's own quota and plan messages first, then the shared patterns."""
    if _QUOTA_TEXT.search(text):
        return "quota"
    if _PLAN_TEXT.search(text):
        return "auth"
    return classify_failure(text)


def _workspace_glob(cwd: Path) -> str:
    """Use a literal absolute directory. Never interpolate rule syntax or a drive root."""
    try:
        resolved = cwd.resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        raise ProviderError("policy", "Copilot: cannot resolve workspace path") from exc
    path = resolved.as_posix()
    literal = r"(?:[A-Za-z]:)?/[\w. -]+(?:/[\w. -]+)*"
    if (
        resolved == resolved.parent
        or not re.fullmatch(literal, path)
        or not re.fullmatch(literal, cwd.absolute().as_posix())
    ):
        raise ProviderError("policy", f"Copilot: unsafe workspace path for a rule: {path!r}")
    return f"{path}/**"


class Copilot(Provider):
    name: ClassVar = "copilot"
    binary: ClassVar = "copilot"
    label: ClassVar = "Copilot"
    direct_quota: ClassVar = False
    workspace_write: ClassVar = True
    write_canary: ClassVar = True
    native_schema: ClassVar = False
    probe_model: ClassVar = AUTO_MODEL
    default_model: ClassVar = AUTO_MODEL
    vendor: ClassVar = "github"
    aliases: ClassVar = ("github-copilot",)
    overage_hint: ClassVar = (
        "keep additional paid usage off in github.com/settings/copilot (budget $0)"
    )
    install_hint: ClassVar = "npm install -g @github/copilot"
    login_hint: ClassVar = "copilot login   (GitHub account; Copilot Free is enough)"

    async def auth_status(self) -> AuthStatus:
        # No zero-cost status command exists, and the token store is never read
        # (invariant 3). A signed-out or plan-less account fails its first run as "auth".
        return AuthStatus(
            signed_in=True,
            subscription=True,
            method="GitHub OAuth, unverified",
            detail="copilot has no login-status command; run 'copilot login' if runs fail",
        )

    async def catalog(self) -> list[ModelInfo]:
        # No list command; "auto" picks among the models the plan includes.
        return [
            ModelInfo(
                id=AUTO_MODEL,
                family=AUTO_MODEL,
                label="Copilot Auto (a model from the plan)",
                pool=POOL,
            )
        ]

    async def quota(self) -> list[QuotaSnapshot]:
        return []

    def check_policy(self, request: TaskRequest) -> None:
        super().check_policy(request)
        if request.access == "workspace-write":
            _workspace_glob(request.cwd)

    def build_run(self, request: TaskRequest, scratch: Path) -> tuple[list[str], bytes]:
        args = list(_ALWAYS)
        args += ["--model", request.model or self.default_model or AUTO_MODEL]
        if request.effort:
            args += ["--reasoning-effort", request.effort]
        if self.settings.max_ai_credits is not None:  # the user's ceiling per task (G9)
            args += ["--max-ai-credits", f"{self.settings.max_ai_credits:g}"]
        writing = request.access == "workspace-write"
        if writing:
            scope = _workspace_glob(request.cwd)
            args += [
                "--disallow-temp-dir",
                "--allow-tool",
                f"read({scope})",
                "--allow-tool",
                f"write({scope})",
            ]
            # git runs programs that its folder names (hooks, fsmonitor); a deny wins
            for place in GIT_PLACES:
                args += ["--deny-tool", f"write({scope.removesuffix('**')}{place})"]
        for tool in WRITE_TOOLS if writing else READ_ONLY_TOOLS:
            args += ["--available-tools", tool]
        for kind in READ_ONLY_DENY:
            if writing and kind == "write":
                continue
            args += ["--deny-tool", kind]
        return args, relay_prompt(request).encode("utf-8")

    def progress_text(self, event: Mapping[str, Any], cwd: Path) -> str | None:
        """``tool.execution_start`` names the tool and its arguments."""
        if event.get("type") != "tool.execution_start":
            return None
        data = as_dict(event.get("data"))
        return describe_tool(data.get("toolName"), data.get("arguments"), cwd)

    def parse_run(self, result: ProcessResult, request: TaskRequest) -> TaskResult:
        if result.killed:
            return self.timeout_result(result, request)
        model = request.model
        text = ""
        output = 0
        exit_code: int | None = None
        premium = 0
        nano_aiu = 0
        denied: list[str] = []
        tools: dict[str, str] = {}
        for event in iter_json_lines(result.stdout_text):
            kind = event.get("type")
            data = as_dict(event.get("data"))
            if kind == "assistant.message":
                model = as_str(data.get("model")) or model
                output += _int(data.get("outputTokens"))
                if as_str(data.get("content")).strip():
                    text = as_str(data.get("content"))
            elif kind == "session.auto_mode_resolved":
                model = as_str(data.get("chosenModel")) or model
            elif kind == "tool.execution_start":
                tools[as_str(data.get("toolCallId"))] = as_str(data.get("toolName"))
            elif kind == "tool.execution_complete" and _was_denied(data):
                call_id = as_str(data.get("toolCallId"))
                denied.append(tools.get(call_id) or _rule_of(data))
            elif kind == "session.usage_checkpoint":
                premium = _int(data.get("totalPremiumRequests"))
                nano_aiu = _int(data.get("totalNanoAiu"))
            elif kind == "result":
                exit_code = _int(event.get("exitCode"), default=-1)
        usage = {"output": output, "premium_requests": premium, "nano_aiu": nano_aiu}
        warnings = (f"copilot was denied: {', '.join(denied)}",) if denied else ()
        if exit_code != 0 or result.returncode != 0:
            message = result.stderr_text.strip()
            error: ErrorKind = classify(message) if message else "failed"
            if exit_code is None and not message:
                error, message = "invalid-output", "no result event in copilot output"
            message = message or f"copilot exited with code {exit_code}"
            return TaskResult(
                provider=self.name,
                ok=False,
                text=text,
                model=model,
                error=error,
                error_message=message[:2000],
                duration_s=result.duration_s,
                usage=usage,
                warnings=warnings,
            )
        if not text.strip() and denied:
            return TaskResult(
                provider=self.name,
                ok=False,
                text="",
                model=model,
                error="denied",
                error_message=f"copilot stopped after denied tools: {', '.join(denied)}",
                duration_s=result.duration_s,
                usage=usage,
                warnings=warnings,
            )
        return TaskResult(
            provider=self.name,
            ok=True,
            text=text,
            model=model,
            duration_s=result.duration_s,
            usage=usage,
            warnings=warnings,
        )


def _int(value: object, *, default: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    return int(value)


def _was_denied(data: dict[str, Any]) -> bool:
    if data.get("success") is not False:
        return False
    error = as_dict(data.get("error"))
    content = as_str(as_dict(data.get("result")).get("content"))
    return error.get("code") == "denied" or content.startswith(_DENIED_PREFIX)


def _rule_of(data: dict[str, Any]) -> str:
    """The rule a denial message names (`` `shell` ``) when no start event named the tool."""
    message = as_str(as_dict(data.get("error")).get("message")) or as_str(
        as_dict(data.get("result")).get("content")
    )
    match = re.search(r"`([^`]+)`", message)
    return match.group(1) if match else "?"
