from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

import pytest

from orchestra.core.errors import ProcessSpawnError, UnsafeExecutableError
from orchestra.core.process import ProcessSession, ProcessSpec

Argv = Callable[..., tuple[str, ...]]


def test_request_response_over_open_stdin(child_argv: Argv, child_env: dict[str, str]) -> None:
    async def scenario() -> tuple[list[dict[str, Any]], str]:
        spec = ProcessSpec(argv=child_argv("rpc"), env=child_env)
        replies = []
        async with ProcessSession(spec) as session:
            for request_id in (1, 2):
                await session.send_line(json.dumps({"id": request_id, "text": "привет"}).encode())
                replies.append(json.loads(await session.read_line(timeout_s=20)))
            stderr = session.stderr_text
        return replies, stderr

    replies, _ = asyncio.run(scenario())
    assert [reply["echo"]["id"] for reply in replies] == [1, 2]
    assert replies[0]["echo"]["text"] == "привет"


def test_read_timeout_and_cleanup(child_argv: Argv, child_env: dict[str, str]) -> None:
    async def scenario() -> None:
        async with ProcessSession(ProcessSpec(argv=child_argv("sleep", "60"), env=child_env)) as s:
            with pytest.raises(TimeoutError):
                await s.read_line(timeout_s=0.5)

    asyncio.run(scenario())


def test_eof_returns_empty_line(child_argv: Argv, child_env: dict[str, str]) -> None:
    async def scenario() -> tuple[bytes, bytes]:
        async with ProcessSession(ProcessSpec(argv=child_argv("env"), env=child_env)) as s:
            return await s.read_line(timeout_s=20), await s.read_line(timeout_s=20)

    first, second = asyncio.run(scenario())
    assert first.startswith(b"{")
    assert second == b""


def test_closed_session_refuses_io(child_argv: Argv, child_env: dict[str, str]) -> None:
    async def scenario() -> None:
        session = ProcessSession(ProcessSpec(argv=child_argv("rpc"), env=child_env))
        async with session:
            pass
        with pytest.raises(ProcessSpawnError, match="not running"):
            await session.send_line(b"{}")
        await session.close()  # idempotent

    asyncio.run(scenario())


def test_session_validates_argv() -> None:
    async def scenario() -> None:
        async with ProcessSession(ProcessSpec(argv=("relative.exe",), env={})):
            pass

    with pytest.raises(UnsafeExecutableError):
        asyncio.run(scenario())
