"""Local models through Ollama (step B.5): no network, no real ``nvidia-smi``."""

from __future__ import annotations

import asyncio
import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra import service
from orchestra.core.config import ProviderSettings
from orchestra.core.errors import ExecutableNotFoundError, OrchestraError
from orchestra.core.resolve import Executable
from orchestra.providers import OpenCode, ollama, opencode
from orchestra.providers.base import Access, ProviderError, TaskRequest
from orchestra.providers.opencode import is_free, run_config
from orchestra.roles import RoleSpec, ensure_independent_critic
from orchestra.routing.weights import model_weight
from tests.unit.test_providers_fake import make, payload, run

# Real functions, saved before the autouse fixture replaces them.
REAL_FETCH = ollama.fetch_json
REAL_GPU = ollama.gpu_memory

SHOW = {
    "qwen3:4b": {"capabilities": ["completion", "tools", "thinking"]},
    "bge-m3:latest": {"capabilities": ["embedding"]},
}


def fake_server(
    monkeypatch: pytest.MonkeyPatch, tags: list[str], show: dict[str, Any] | None = None
) -> None:
    def fetch(path: str, body: dict[str, Any] | None = None) -> dict[str, Any] | None:
        if path == "/api/version":
            return {"version": "0.40.22"}
        if path == "/api/tags":
            return {"models": [{"name": name} for name in tags] + ["junk", {"size": 1}]}
        assert path == "/api/show" and body is not None
        return (show or SHOW).get(body["model"])

    monkeypatch.setattr(ollama, "fetch_json", fetch)


def test_local_state_splits_models_by_tool_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_server(monkeypatch, ["qwen3:4b", "bge-m3:latest", "gone:1b"])
    state = asyncio.run(ollama.local_state())
    assert state.version == "0.40.22"
    assert state.tool_models == ("qwen3:4b",)
    assert state.other_models == ("bge-m3:latest", "gone:1b")
    monkeypatch.setattr(ollama, "fetch_json", lambda *_, **__: None)
    assert asyncio.run(ollama.local_state()) == ollama.LocalState(None)


class _Response(io.BytesIO):
    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def test_fetch_json_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []

    def answer(data: bytes) -> Any:
        def open_(request: Any, timeout: float) -> _Response:
            sent.append((request.full_url, request.data, timeout))
            return _Response(data)

        return open_

    monkeypatch.setattr(ollama._OPENER, "open", answer(b'{"version": "1"}'))
    assert REAL_FETCH("/api/show", {"model": "m"}) == {"version": "1"}
    assert sent[-1] == ("http://127.0.0.1:11434/api/show", b'{"model": "m"}', 5.0)
    monkeypatch.setattr(ollama._OPENER, "open", answer(b"not json"))
    assert REAL_FETCH("/api/version") is None
    monkeypatch.setattr(ollama._OPENER, "open", answer(b"[1, 2]"))
    assert REAL_FETCH("/api/version") is None

    def refused(request: Any, timeout: float) -> _Response:
        raise ConnectionRefusedError

    monkeypatch.setattr(ollama._OPENER, "open", refused)
    assert REAL_FETCH("/api/version") is None


def test_gpu_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> Executable:
        raise ExecutableNotFoundError(name, [])

    monkeypatch.setattr(ollama, "resolve_executable", missing)
    assert asyncio.run(REAL_GPU()) is None
    script = "print('NVIDIA GeForce RTX 4050 Laptop GPU, 6141 MiB')"
    fake = Executable("nvidia-smi", Path(sys.executable), ("-c", script))
    monkeypatch.setattr(ollama, "resolve_executable", lambda *_: fake)
    assert asyncio.run(REAL_GPU()) == "NVIDIA GeForce RTX 4050 Laptop GPU, 6141 MiB"


def test_local_models_are_free_pinned_and_in_their_own_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_server(monkeypatch, ["qwen3:4b"])
    assert is_free("ollama/qwen3:4b") and not is_free("ollama/")
    assert OpenCode.pool_of_model("ollama/qwen3:4b") == "local"
    config = json.loads(run_config("ollama/qwen3:4b"))
    assert config["enabled_providers"] == ["ollama"]
    block = config["provider"]["ollama"]
    assert block["options"]["baseURL"] == "http://127.0.0.1:11434/v1"
    assert list(block["models"]) == ["qwen3:4b"]
    assert "provider" not in json.loads(run_config("opencode/iceman-free"))
    result = run(make(OpenCode), TaskRequest("x", tmp_path, model="ollama/qwen3:4b"))
    assert result.ok, result.error_message
    sent = json.loads(payload(result.text)["env"]["OPENCODE_CONFIG_CONTENT"])
    assert sent["provider"]["ollama"]["models"] == {"qwen3:4b": {"name": "qwen3:4b"}}
    write = run(
        make(OpenCode, "probe-work"),
        TaskRequest("edit", tmp_path, model="ollama/qwen3:4b", access="workspace-write"),
    )
    assert write.ok and (tmp_path / "app.py").is_file()
    pinned = json.loads(payload(write.text)["env"]["OPENCODE_CONFIG_CONTENT"])
    assert pinned["small_model"] == "ollama/qwen3:4b" and pinned["enabled_providers"] == ["ollama"]
    assert (
        pinned["provider"] == sent["provider"]
        and pinned["permission"]["external_directory"] == "deny"
    )
    assert model_weight("ollama/qwen3:4b", None) == pytest.approx(0.1)


def test_catalog_adds_local_tool_models(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_server(monkeypatch, ["qwen3:4b", "bge-m3:latest"])
    ids = [m.id for m in asyncio.run(make(OpenCode).catalog())]
    assert "ollama/qwen3:4b" in ids and "ollama/bge-m3:latest" not in ids
    blocked = asyncio.run(make(OpenCode, blocked_models=("qwen3",)).catalog())
    assert "ollama/qwen3:4b" not in [m.id for m in blocked]


def test_doctor_reports_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    def rows() -> list[tuple[str, str, str]]:
        checks = asyncio.run(service.doctor({"opencode": make(OpenCode)}))
        return [(c.name, c.status, c.detail) for c in checks if c.name in ("ollama", "gpu")]

    [(name, status, detail)] = rows()
    assert (name, status) == ("ollama", "info") and "not running" in detail

    fake_server(monkeypatch, ["qwen3:4b"])

    async def gpu() -> str:
        return "RTX 4050, 6141 MiB"

    monkeypatch.setattr(ollama, "gpu_memory", gpu)
    assert rows() == [
        ("ollama", "ok", "0.40.22; models with tool calls: qwen3:4b"),
        ("gpu", "info", "RTX 4050, 6141 MiB"),
    ]
    fake_server(monkeypatch, ["bge-m3:latest"])
    assert rows()[0][1] == "warn"


def test_local_models_never_review() -> None:
    with pytest.raises(OrchestraError, match="local model"):
        ensure_independent_critic(RoleSpec("opencode", "Ollama/qwen3:4b"), "openai")
    ensure_independent_critic(RoleSpec("opencode", "opencode/iceman-free"), "openai")


@pytest.mark.parametrize(
    ("name", "cloud"),
    [
        ("gpt-oss:120b-cloud", True),
        ("x:cloud", True),
        ("deepseek-cloud", True),
        ("Qwen3:4B-CLOUD", True),
        ("qwen3:4b", False),
        ("cloudy:7b", False),
    ],
)
def test_cloud_names(name: str, cloud: bool) -> None:
    assert ollama.is_cloud_name(name) is cloud
    assert is_free(f"ollama/{name}") is not cloud


def test_only_downloaded_local_tool_models_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    show = {
        **SHOW,
        "remote:1b": {"capabilities": ["tools"], "remote_host": "https://ollama.com:443"},
    }
    fake_server(monkeypatch, ["qwen3:4b", "bge-m3:latest", "remote:1b"], show)
    refused = {
        "ollama/gpt-oss:120b-cloud": "cloud",
        "ollama/remote:1b": "cloud",
        "ollama/missing:7b": "not downloaded",
        "ollama/bge-m3:latest": "cannot call tools",
    }
    for model, reason in refused.items():
        allowed = make(OpenCode, "leaky", allowed_models=(model,))  # even when the user allows
        result = run(allowed, TaskRequest("x", tmp_path, model=model))
        assert result.error == "policy" and reason in (result.error_message or ""), model
    assert not (tmp_path / "canary.txt").exists(), "a refused model must not start the CLI"
    assert not is_free("OLLAMA/qwen3:4b"), "OpenCode's provider id is lowercase"
    state = asyncio.run(ollama.local_state())
    assert state.tool_models == ("qwen3:4b",)
    assert "remote:1b" in state.other_models


@pytest.mark.parametrize("name", [".opencode", "opencode.json", "opencode.jsonc"])
@pytest.mark.parametrize("access", ["read-only", "workspace-write"])
def test_a_project_with_opencode_settings_is_refused(
    tmp_path: Path, name: str, access: Access
) -> None:
    """OpenCode 1.19.6 runs plugins from there whatever its flags say (live, 2026-12-23)."""
    work = tmp_path / "repo" / "src"
    work.mkdir(parents=True)
    provider = OpenCode(ProviderSettings())
    request = TaskRequest(prompt="hi", cwd=work, access=access)
    provider.check_policy(request)
    (tmp_path / "repo" / name).mkdir()
    with pytest.raises(ProviderError, match="would run code from"):
        provider.check_policy(request)


def test_the_users_own_opencode_settings_are_no_obstacle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "home" / ".opencode").mkdir(parents=True)
    (tmp_path / "home" / "repo").mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    assert opencode.project_settings(tmp_path / "home" / "repo") is None
