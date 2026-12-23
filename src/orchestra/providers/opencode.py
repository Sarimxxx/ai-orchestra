"""OpenCode (``opencode``) as a whole agent, part 1: free OpenCode Zen models.

Verified on opencode 1.19.6 — OpenCode **V1**; the V2 docs (``permissions`` lists,
``policies``) are for ``opencode2`` and a V2 key aborts V1 (2026-12-16):

* ``opencode run --format json -m <provider/model>`` with the prompt on stdin and no
  message argument runs one turn. Events: ``step_start``, ``tool_use``, ``text``
  (``part.text``), ``step_finish`` (``part.reason`` ``tool-calls``/``stop``,
  ``part.tokens``) and ``{"type": "error", "error": {"name", "data": {"message"}}}``.
* A hostile repository is real code execution, also in a read-only run. A second loader
  imports ``.opencode/{plugin,plugins}/*.{js,ts}`` and the ``plugins`` of every ``opencode.json``
  in the folders above, whatever ``--pure`` and ``OPENCODE_DISABLE_PROJECT_CONFIG=1`` say
  (live, 2026-12-23; the check of 2026-12-16 used a plugin function, which only the first
  loader runs, and missed it). No flag stops it, so a run is refused where such files exist
  (:func:`project_settings`). The two flags stay for the first loader.
* The inline ``OPENCODE_CONFIG_CONTENT`` below beats project config and makes the run
  read-only (without it ``run`` allows every tool). Re-verified by ``orchestra doctor --deep``.
* ``opencode models`` lists OpenCode Zen models (``opencode/*``) with no login at all.
* Credentials live in ``~/.local/share/opencode/auth.json``, a plain file: never read.
* Workspace-write enables only file edits beyond read-only (live write canary passed,
  2026-12-23).
* Only models free by their id run on their own: ``opencode/*-free`` (Zen) and
  ``openrouter/*:free``. Anything else (Groq, Gemini API free tier, …) needs the user file's
  ``[providers.opencode] allowed_models``, and ``doctor`` warns that billing on that key
  must stay off: a repository's role spec must never reach a paid key kept in OpenCode's
  store. Catalog ``cost`` is no proof of free (``openrouter/google/lyria-4`` lists 0).

Part 2 (step B.4), verified 2026-12-16:

* ``run`` makes a hidden second call (``agent=title small=true``) on the provider's small
  model, which could be a paid one; ``--title`` removes that call. The run config also
  pins ``small_model`` to the task's model and loads only that model's provider
  (``enabled_providers``).
* Providers other than Zen appear only once a key sits in OpenCode's store
  (``opencode providers login``, done by the user); ``*_API_KEY`` variables never reach it.
* GitHub Models is not an OpenCode 1.19.6 provider.
* Local models (``ollama/<name>``, step B.5) run through Ollama: see ``ollama.py``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar

from orchestra.core.config import ProviderSettings
from orchestra.core.models import QuotaSnapshot
from orchestra.core.process import ProcessResult
from orchestra.core.progress import describe_tool
from orchestra.providers import ollama
from orchestra.providers.base import (
    GIT_NAMES,
    AuthStatus,
    ErrorKind,
    HealthStatus,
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

#: What makes OpenCode look for plugins in a project.
PROJECT_SETTINGS = (".opencode", "opencode.json", "opencode.jsonc")
#: git's own files; ``*`` also matches ``/`` here.
GIT_PLACES = tuple(
    place.format(name) for name in GIT_NAMES for place in ("{}", "{}/*", "*/{}", "*/{}/*")
)
ZEN_POOL = "opencode-zen"
#: Local models: no quota window, no bill; the router still prefers listed roles first.
LOCAL_POOL = "local"
FREE_MODEL = "opencode/deepseek-v4.1-flash-free"
RUN_TITLE = "orchestra"
_READ_ONLY: dict[str, object] = {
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
}
#: V1 config passed inline; it outranks every config file the run can find.
READ_ONLY_CONFIG = json.dumps(_READ_ONLY, separators=(",", ":"))


def run_config(model: str, *, writing: bool = False) -> str:
    """Pin the requested model in both access modes."""
    provider, _, name = model.partition("/")
    pinned = json.loads(READ_ONLY_CONFIG)
    pinned.update(enabled_providers=[provider], small_model=model)
    if writing:
        # Deny unlisted tools (including MCP), then allow only file operations.
        pinned["permission"] = {
            "*": "deny",
            "read": "allow",
            "glob": "allow",
            "grep": "allow",
            "list": "allow",
            **pinned["permission"],
            # git runs programs that its folder names (hooks, fsmonitor); the last match wins
            "edit": {"*": "allow", **dict.fromkeys(GIT_PLACES, "deny")},
        }
        # OpenCode puts what "tools" says before the permissions, and the last match wins: an
        # "edit" from there would come before "*" and lose to it (live, 2026-12-23)
        pinned["tools"] = {"bash": False, "webfetch": False, "task": False}
    if provider == "ollama":
        pinned["provider"] = {"ollama": ollama.provider_block(name)}
    return json.dumps(pinned, separators=(",", ":"))


class OpenCode(Provider):
    name: ClassVar = "opencode"
    binary: ClassVar = "opencode"
    label: ClassVar = "OpenCode"
    direct_quota: ClassVar = False
    workspace_write: ClassVar = True
    write_canary: ClassVar = True
    native_schema: ClassVar = False
    probe_model: ClassVar = FREE_MODEL
    default_model: ClassVar = FREE_MODEL
    vendor: ClassVar = "opencode"
    overage_hint: ClassVar = (
        "use only free models (opencode/*-free, openrouter/*:free) or keys with billing off"
    )
    install_hint: ClassVar = "npm install -g opencode-ai"
    # No login_hint: the free Zen models need none (OpenRouter keys: docs/providers.md).

    @classmethod
    def is_free_model(cls, model: str | None) -> bool:
        return is_free(model or FREE_MODEL)

    @classmethod
    def pool_of_model(cls, model: str | None) -> str:
        provider = (model or FREE_MODEL).partition("/")[0]
        if provider == "ollama":
            return LOCAL_POOL
        return ZEN_POOL if provider == "opencode" else f"opencode-{provider}"

    def extra_env(self) -> dict[str, str]:
        return {
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
            "OPENCODE_CONFIG_CONTENT": READ_ONLY_CONFIG,
        }

    def run_env(self, request: TaskRequest) -> dict[str, str]:
        env = self.child_env()
        env["OPENCODE_CONFIG_CONTENT"] = run_config(
            request.model or self.default_model or FREE_MODEL,
            writing=request.access == "workspace-write",
        )
        return env

    @classmethod
    def can_write(cls, model: str | None, settings: ProviderSettings) -> bool:
        return super().can_write(model, settings) and _allowed(model or FREE_MODEL, settings)

    def is_allowed(self, model_id: str) -> bool:
        return _allowed(model_id, self.settings)

    def billing_warnings(self) -> list[str]:
        paid_capable = sorted(
            {m.lower().partition("/")[0] for m in self.settings.allowed_models if not is_free(m)}
        )
        return [
            f"allowed_models use your {provider!r} key in OpenCode's store: keep billing "
            "off on that account, or a model there can bill you"
            for provider in paid_capable
        ]

    async def auth_status(self) -> AuthStatus:
        # Zen's free models need no login; keys for other providers stay in OpenCode's
        # own store, which is never read.
        only_free = all(is_free(m) for m in self.settings.allowed_models)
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
        local = await ollama.local_state()
        listed = parse_models(result.stdout_text)
        listed += parse_models("".join(f"ollama/{name}\n" for name in local.tool_models))
        return [
            model for model in listed if self.is_allowed(model.id) and not self.is_blocked(model.id)
        ]

    async def health(self) -> list[tuple[str, HealthStatus, str]]:
        local = await ollama.local_state()
        if local.version is None:
            return [("ollama", "info", f"not running at {ollama.OLLAMA_URL}: no local models")]
        rows: list[tuple[str, HealthStatus, str]] = []
        if local.tool_models:
            names = ", ".join(local.tool_models)
            rows.append(("ollama", "ok", f"{local.version}; models with tool calls: {names}"))
        else:
            rows.append(("ollama", "warn", f"{local.version}; no downloaded model can call tools"))
        gpu = await ollama.gpu_memory()
        rows.append(("gpu", "info", gpu or "no NVIDIA GPU found (nvidia-smi); CPU is slow"))
        return rows

    async def quota(self) -> list[QuotaSnapshot]:
        return []

    def check_policy(self, request: TaskRequest) -> None:
        super().check_policy(request)
        model = request.model or self.default_model or FREE_MODEL
        if model.startswith("ollama/") and ollama.is_cloud_name(model.removeprefix("ollama/")):
            raise ProviderError("policy", f"OpenCode: {model!r} is an Ollama cloud model")
        if not self.is_allowed(model):
            raise ProviderError(
                "policy",
                f"OpenCode: model {model!r} is not free by its id; list it in "
                "[providers.opencode] allowed_models of your user config to allow it",
            )
        if model.startswith("ollama/"):
            problem = ollama.local_model_problem(model.removeprefix("ollama/"))
            if problem:
                raise ProviderError("policy", f"OpenCode: {model!r} {problem}")
        if found := project_settings(request.cwd):
            raise ProviderError(
                "denied",  # another agent can do it
                f"OpenCode would run code from {found}, even in a read-only run: use another agent "
                "for this project",
            )

    def build_run(self, request: TaskRequest, scratch: Path) -> tuple[list[str], bytes]:
        model = request.model or self.default_model or FREE_MODEL
        args = ["run", "--pure", "--format", "json", "-m", model, "--title", RUN_TITLE]
        if request.effort:
            args += ["--variant", request.effort]
        return args, relay_prompt(request).encode("utf-8")

    def progress_text(self, event: Mapping[str, Any], cwd: Path) -> str | None:
        """``tool_use`` parts (``read``, ``glob``, ``bash``…) with their input."""
        if event.get("type") != "tool_use":
            return None
        part = as_dict(event.get("part"))
        return describe_tool(part.get("tool"), as_dict(part.get("state")).get("input"), cwd)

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


def project_settings(cwd: Path) -> Path | None:
    """OpenCode settings in ``cwd`` or any folder above it.

    OpenCode takes plugins from them, which is code of whoever wrote the repository, or of an
    agent that worked there before. The settings in your home folder are your own."""
    start, home = cwd.resolve(), Path.home().resolve()
    for folder in (start, *start.parents):
        for name in PROJECT_SETTINGS if folder != home else ():
            if os.path.lexists(folder / name):
                return folder / name
    return None


def _allowed(model_id: str, settings: ProviderSettings) -> bool:
    if model_id.lower().startswith("ollama/"):
        return is_free(model_id)
    return is_free(model_id) or model_id.lower() in (m.lower() for m in settings.allowed_models)


def is_zen_free(model_id: str) -> bool:
    """An OpenCode Zen model offered at no cost (``opencode/<name>-free``)."""
    provider, _, name = model_id.lower().partition("/")
    return provider == "opencode" and len(name) > len("-free") and name.endswith("-free")


def is_free(model_id: str) -> bool:
    """Free by its id alone: Zen ``*-free``, an OpenRouter ``:free`` variant or an Ollama
    model that is not a cloud one (``check_policy`` then asks Ollama it is local)."""
    if model_id.startswith("ollama/"):  # exact case: OpenCode's provider id is "ollama"
        name = model_id.removeprefix("ollama/")
        return bool(name) and not ollama.is_cloud_name(name)
    provider, _, name = model_id.lower().partition("/")
    if provider == "openrouter":
        return len(name) > len(":free") and name.endswith(":free")
    return is_zen_free(model_id)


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
