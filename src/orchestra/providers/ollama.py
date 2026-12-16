"""Local models through Ollama, reached by OpenCode (step B.5, minimal).

Verified 2026-12-16 (Ollama 0.40.22, opencode 1.19.6):

* OpenCode 1.19.6 does **not** discover Ollama by itself (``opencode models ollama``:
  "Provider not found"); the run config declares it as an OpenAI-compatible provider at
  ``http://127.0.0.1:11434/v1``. A read-only ``qwen3:4b`` run answered in 99 s cold.
* ``ollama list`` starts the Ollama app when it is not running, so we only speak HTTP:
  ``/api/version``, ``/api/tags`` and ``/api/show`` (``capabilities`` holds ``tools``; an
  OpenCode agent needs tool calls).
* The address is fixed: a repository or role spec can never point a run elsewhere.
* Ollama **cloud** models (``…-cloud`` tags) run on ollama.com under the user's Ollama
  account: neither local nor surely free, so they are refused. Only a downloaded model
  that ``/api/show`` describes, with tool calls and no ``remote_host``/``remote_model``
  (field names from the Ollama docs, not seen live: no cloud model here), may run.
"""

from __future__ import annotations

import asyncio
import json
import urllib.request
from dataclasses import dataclass
from typing import Any

from orchestra.core.env import build_child_env
from orchestra.core.errors import OrchestraError
from orchestra.core.process import ProcessSpec, run_process
from orchestra.core.resolve import resolve_executable

OLLAMA_URL = "http://127.0.0.1:11434"
_TIMEOUT_S = 5.0
#: Never through a proxy: the server is on this machine.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def provider_block(name: str) -> dict[str, object]:
    """OpenCode V1 ``provider`` entry that exposes one local model."""
    return {
        "npm": "@ai-sdk/openai-compatible",
        "name": "Ollama",
        "options": {"baseURL": f"{OLLAMA_URL}/v1"},
        "models": {name: {"name": name}},
    }


def fetch_json(path: str, body: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """GET (or POST ``body``) a local Ollama endpoint; ``None`` when it does not answer."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    # The scheme and host are the fixed constant above; only the path varies.
    request = urllib.request.Request(f"{OLLAMA_URL}{path}", data=data)  # noqa: S310
    try:
        with _OPENER.open(request, timeout=_TIMEOUT_S) as response:
            parsed = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):  # URLError, timeouts and bad JSON
        return None
    return parsed if isinstance(parsed, dict) else None


_REMOTE_KEYS = ("remote_host", "remote_model")


def is_cloud_name(name: str) -> bool:
    """``gpt-oss:120b-cloud``, ``x:cloud``, ``x-cloud``: an Ollama cloud model."""
    base, _, tag = name.lower().partition(":")
    return tag == "cloud" or tag.endswith("-cloud") or base.endswith("-cloud")


def _unfit(name: str, show: dict[str, Any] | None) -> str | None:
    if is_cloud_name(name) or (show is not None and any(show.get(k) for k in _REMOTE_KEYS)):
        return "an Ollama cloud model runs on ollama.com, not on this machine"
    if show is None:
        return f"not downloaded, or Ollama is not running at {OLLAMA_URL}"
    if "tools" not in (show.get("capabilities") or []):
        return "cannot call tools, which an OpenCode agent needs"
    return None


def local_model_problem(name: str) -> str | None:
    """Why ``name`` may not run as a local model, or ``None`` when it may."""
    if is_cloud_name(name):
        return _unfit(name, None)
    return _unfit(name, fetch_json("/api/show", {"model": name}))


@dataclass(frozen=True, slots=True)
class LocalState:
    version: str | None
    #: Downloaded local models that can call tools (usable as an OpenCode agent).
    tool_models: tuple[str, ...] = ()
    #: Everything else: no tool calls (embeddings, plain chat) or cloud models.
    other_models: tuple[str, ...] = ()


async def local_state() -> LocalState:
    version = await asyncio.to_thread(fetch_json, "/api/version")
    if version is None:
        return LocalState(None)
    tags = await asyncio.to_thread(fetch_json, "/api/tags") or {}
    names = [
        str(model.get("name"))
        for model in tags.get("models", [])
        if isinstance(model, dict) and model.get("name")
    ]
    shows = await asyncio.gather(
        *(asyncio.to_thread(fetch_json, "/api/show", {"model": name}) for name in names)
    )
    tools: list[str] = []
    other: list[str] = []
    for name, show in zip(names, shows, strict=True):
        (other if _unfit(name, show) else tools).append(name)
    return LocalState(str(version.get("version", "?")), tuple(tools), tuple(other))


async def gpu_memory() -> str | None:
    """``name, total MiB`` of each NVIDIA GPU, or ``None`` without ``nvidia-smi``."""
    try:
        exe = resolve_executable("nvidia-smi")
    except OrchestraError:
        return None
    query = ("--query-gpu=name,memory.total", "--format=csv,noheader")
    result = await run_process(
        ProcessSpec(argv=exe.argv(*query), env=build_child_env(), timeout_s=30)
    )
    lines = [line.strip() for line in result.stdout_text.splitlines() if line.strip()]
    return "; ".join(lines) if result.ok and lines else None
