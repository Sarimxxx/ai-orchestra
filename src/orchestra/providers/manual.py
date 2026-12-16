"""Manual relay: a human carries the prompt to a web chat and brings the answer back.

Web subscriptions (chatgpt.com, gemini.google.com, claude.ai) have no CLI we may drive:
automating them would mean scraping a site or reusing its session, which ADR 0001 rules
out. Instead the prompt is written to a file, the person pastes it into the chat of their
choice and saves the reply next to it. Nothing here talks to the network.

The human only sees the prompt text, not the repository, and can do nothing but answer:
write access is refused. The relay never runs unless it is named explicitly
(``--provider manual``, ``--members codex,manual``); the router never picks it.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from orchestra.core.config import ProviderSettings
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
)

RELAY_MODEL = "web"
_FENCE = re.compile(r"```(?:json)?\s*\n(.*?)\n\s*```", re.DOTALL | re.IGNORECASE)

Notify = Callable[[str], None]


def _stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def relay_prompt(request: TaskRequest) -> str:
    """The text the human pastes; asks for bare JSON when a schema is required."""
    if request.json_schema is None:
        return request.prompt
    schema = json.dumps(request.json_schema, ensure_ascii=False, indent=2)
    return (
        f"{request.prompt}\n\n"
        "---\n"
        "Reply with ONE JSON object only (no prose around it) that matches this JSON "
        f"Schema exactly; every property is required:\n\n```json\n{schema}\n```\n"
    )


def extract_json(text: str) -> dict[str, Any] | None:
    """The JSON object in a pasted reply: bare, or inside a ```json fence."""
    candidates = [text.strip(), *(match.strip() for match in _FENCE.findall(text))]
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


class ManualRelay(Provider):
    """A person with a web chat, reached through two files in the relay folder."""

    name = "manual"
    binary = ""
    label = "Manual relay"
    direct_quota = False
    probe_model = RELAY_MODEL
    human = True
    vendor = "human"

    def __init__(
        self,
        settings: ProviderSettings,
        *,
        environ: Mapping[str, str] | None = None,
        relay_dir: Path,
        notify: Notify = _stderr,
        poll_s: float = 1.0,
    ) -> None:
        super().__init__(settings, environ=environ)
        self.relay_dir = relay_dir
        self._notify = notify
        self._poll_s = poll_s

    async def version(self) -> str:
        return f"human relay via {self.relay_dir}"

    async def auth_status(self) -> AuthStatus:
        return AuthStatus(signed_in=True, subscription=True, method="human relay")

    async def catalog(self) -> list[ModelInfo]:
        return [ModelInfo(id=RELAY_MODEL, family="manual", label="Web chat (human)", pool="manual")]

    async def quota(self) -> list[QuotaSnapshot]:
        return []

    def check_policy(self, request: TaskRequest) -> None:
        super().check_policy(request)
        if request.access != "read-only":
            raise ProviderError(
                "policy", "the manual relay only answers; it cannot edit a workspace"
            )

    def build_run(self, request: TaskRequest, scratch: Path) -> tuple[list[str], bytes]:
        raise ProviderError("policy", "the manual relay launches no program")

    def parse_run(self, result: ProcessResult, request: TaskRequest) -> TaskResult:
        raise ProviderError("policy", "the manual relay launches no program")

    async def run(self, request: TaskRequest) -> TaskResult:
        started = time.monotonic()
        try:
            self.check_policy(request)
        except ProviderError as exc:
            return self._failure(exc.kind, str(exc), started)
        self.relay_dir.mkdir(parents=True, exist_ok=True)
        stem = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
        prompt_file = self.relay_dir / f"{stem}.prompt.md"
        answer_file = self.relay_dir / f"{stem}.answer.md"
        prompt_file.write_text(relay_prompt(request), encoding="utf-8")
        timeout = request.timeout_s or self.settings.timeout_s
        self._notify(
            f"[manual relay] paste the prompt into any web chat:\n  {prompt_file}\n"
            f"then save the full reply as:\n  {answer_file}\n"
            f"(waiting up to {timeout / 60:.0f} min; Ctrl+C to give up)"
        )
        text = await self._wait_for(answer_file, timeout)
        if text is None:
            return self._failure("timeout", f"no answer saved to {answer_file} in time", started)
        if not text.strip():
            return self._failure("invalid-output", f"{answer_file} is empty", started)
        structured = None
        if request.json_schema is not None:
            structured = extract_json(text)
            if structured is None:
                return self._failure(
                    "invalid-output", f"{answer_file} holds no JSON object", started
                )
        return TaskResult(
            provider=self.name,
            ok=True,
            text=text.strip(),
            model=RELAY_MODEL,
            duration_s=time.monotonic() - started,
            structured=structured,
        )

    async def _wait_for(self, path: Path, timeout_s: float) -> str | None:
        """The file's text once it exists and has stopped changing; ``None`` on timeout."""
        deadline = time.monotonic() + timeout_s
        last: tuple[int, int] | None = None
        while time.monotonic() < deadline:
            try:
                stat = path.stat()
            except FileNotFoundError:
                last = None
            else:
                current = (stat.st_size, stat.st_mtime_ns)
                if current == last and stat.st_size > 0:
                    return path.read_text(encoding="utf-8-sig", errors="replace")
                last = current
            await asyncio.sleep(self._poll_s)
        return None

    def _failure(self, kind: ErrorKind, message: str, started: float) -> TaskResult:
        return TaskResult(
            provider=self.name,
            ok=False,
            text="",
            model=RELAY_MODEL,
            error=kind,
            error_message=message,
            duration_s=time.monotonic() - started,
        )
