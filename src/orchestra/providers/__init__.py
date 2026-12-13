"""Adapters for the official agent CLIs. Each one runs the unmodified binary as a whole
agent on a self-contained task (ADR 0001, invariant 4)."""

from orchestra.providers.antigravity import Antigravity
from orchestra.providers.base import (
    AuthStatus,
    ModelInfo,
    Provider,
    ProviderError,
    TaskRequest,
    TaskResult,
)
from orchestra.providers.claude_code import ClaudeCode
from orchestra.providers.codex import Codex

__all__ = [
    "Antigravity",
    "AuthStatus",
    "ClaudeCode",
    "Codex",
    "ModelInfo",
    "Provider",
    "ProviderError",
    "TaskRequest",
    "TaskResult",
]
