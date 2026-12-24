from __future__ import annotations

from typing import Any

import pytest

from orchestra.providers import ollama


@pytest.fixture(autouse=True)
def _no_local_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unit tests never reach a real Ollama server or ``nvidia-smi``."""

    def absent(path: str, body: dict[str, Any] | None = None) -> None:
        return None

    async def no_gpu() -> None:
        return None

    monkeypatch.setattr(ollama, "fetch_json", absent)
    monkeypatch.setattr(ollama, "gpu_memory", no_gpu)
