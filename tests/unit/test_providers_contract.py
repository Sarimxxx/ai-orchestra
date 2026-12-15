"""Parsers against sanitized output captured from the real CLIs on 2026-12-13."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orchestra.core.config import ClaudeCodeSettings, ProviderSettings
from orchestra.core.process import ProcessResult
from orchestra.providers import Antigravity, ClaudeCode, Codex, ProviderError, TaskRequest
from orchestra.providers.antigravity import READ_ONLY_SETTINGS, parse_models, parse_usage
from orchestra.providers.base import classify_failure, iter_json_lines, safe_token
from orchestra.providers.claude_code import quota_from_rate_info
from orchestra.providers.codex import overage_warnings, parse_catalog, quota_from_rate_limits

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "cli"
REQUEST = TaskRequest(prompt="Reply OK", cwd=Path())


def captured(name: str, *, returncode: int = 0) -> ProcessResult:
    return ProcessResult(
        argv=("x.exe",),
        returncode=returncode,
        stdout=(FIXTURES / name).read_bytes(),
        stderr=b"",
        duration_s=1.5,
    )


def test_claude_stream_success() -> None:
    result = ClaudeCode(ClaudeCodeSettings()).parse_run(captured("claude_stream_ok.jsonl"), REQUEST)
    assert result.ok
    assert result.text == "OK"
    assert result.model == "claude-haiku-5-5"
    assert result.usage == {"input": 2, "output": 4}
    assert not result.warnings
    [snapshot] = result.quota
    five_hour, weekly = snapshot.windows
    assert (five_hour.kind, five_hour.used_fraction) == ("5h", 0.52)
    assert (weekly.kind, weekly.used_fraction) == ("weekly", 0.54)
    assert five_hour.resets_at == datetime.fromtimestamp(1797180000, UTC)


def test_claude_missing_window_is_unknown_not_zero() -> None:
    """Regression #115892: five_hour may disappear from unifiedWindows."""
    snapshot = quota_from_rate_info({"unifiedWindows": {"seven_day": {"utilization": 0.4}}})
    assert snapshot.windows[0].kind == "5h"
    assert snapshot.windows[0].used_fraction is None
    assert snapshot.windows[1].used_fraction == 0.4


def test_codex_exec_success() -> None:
    result = Codex(ProviderSettings()).parse_run(captured("codex_exec_ok.jsonl"), REQUEST)
    assert result.ok
    assert result.text == "OK"
    assert result.usage == {"input": 14913, "output": 5}


def test_agy_stream_success() -> None:
    request = TaskRequest(prompt="Reply OK", cwd=Path(), model="gemini-4-hydrogen-low")
    result = Antigravity(ProviderSettings()).parse_run(captured("agy_stream_ok.jsonl"), request)
    assert result.ok
    assert result.text.strip() == "OK"
    assert result.model == "gemini-4-hydrogen-low"
    assert result.usage == {"input": 19852, "output": 35}


def test_codex_rate_limits_by_window_length() -> None:
    response = json.loads((FIXTURES / "codex_rate_limits.json").read_text(encoding="utf-8"))
    snapshot = quota_from_rate_limits(response)
    assert [w.kind for w in snapshot.windows] == ["5h", "weekly"]
    assert all(w.used_fraction == 0.0 for w in snapshot.windows)
    assert snapshot.windows[0].resets_at == datetime.fromtimestamp(1797188129, UTC)
    assert overage_warnings(response) == []


def test_codex_weekly_in_primary_is_classified_by_duration() -> None:
    """On some plans `primary` carries the weekly window and `secondary` is null."""
    response = {"rateLimits": {"primary": {"usedPercent": 40, "windowDurationMins": 10080},
                               "secondary": None}}  # fmt: skip
    [window] = quota_from_rate_limits(response).windows
    assert (window.kind, window.used_fraction) == ("weekly", 0.4)


def test_codex_overage_warnings() -> None:
    response = {"rateLimits": {"credits": {"hasCredits": True}, "spendControlReached": True}}
    assert len(overage_warnings(response)) == 2


def test_codex_catalog_lists_only_visible_models() -> None:
    models = parse_catalog((FIXTURES / "codex_models.json").read_text(encoding="utf-8"))
    assert [m.id for m in models] == ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna"]
    assert "persistent" in models[0].efforts
    assert models[1].default_effort == "medium"
    with pytest.raises(ProviderError):
        parse_catalog("no json here")


def test_agy_usage_groups() -> None:
    data = json.loads((FIXTURES / "agy_usage.json").read_text(encoding="utf-8"))
    gemini, third_party = parse_usage(data)
    assert gemini.pool == "Gemini Models"
    assert [w.kind for w in gemini.windows] == ["5h", "weekly"]
    assert gemini.windows[0].used_fraction == 0.0
    assert gemini.windows[1].used_fraction == pytest.approx(0.0921, abs=1e-3)
    assert third_party.pool == "Claude and GPT models"
    assert third_party.windows[0].resets_at is None


def test_agy_usage_errors() -> None:
    with pytest.raises(ProviderError) as info:
        parse_usage({"status": "ERROR", "error": "RESOURCE_EXHAUSTED"})
    assert info.value.kind == "quota"
    with pytest.raises(ProviderError, match="no quota groups"):
        parse_usage({"status": "SUCCESS", "command": {"data": {"groups": []}}})


def test_agy_models() -> None:
    models = {m.id: m for m in parse_models((FIXTURES / "agy_models.txt").read_text("utf-8"))}
    assert len(models) == 20
    neon = models["gemini-4-neon-xhigh"]
    assert (neon.family, neon.efforts, neon.pool) == ("gemini-4-neon", ("xhigh",), "Gemini Models")
    assert models["claude-opus-5-5-high"].pool == "Claude and GPT models"
    assert models["gemini-pro-orchestrator"].efforts == ()


def test_agy_read_only_settings_deny_writes_and_commands() -> None:
    deny = json.loads(READ_ONLY_SETTINGS)["permissions"]["deny"]
    assert "write_file(*)" in deny
    assert "command(regex:.*)" in deny


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("You've hit your usage limit.", "quota"),
        ("RESOURCE_EXHAUSTED (code 429): Individual quota reached.", "quota"),
        ("Error: authentication required", "auth"),
        ("You are not logged into Antigravity.", "auth"),
        ("Not logged in", "auth"),
        ("segfault", "failed"),
    ],
)
def test_classify_failure(text: str, kind: str) -> None:
    assert classify_failure(text) == kind


def test_iter_json_lines_skips_noise() -> None:
    text = 'banner\n{"a": 1}\n{broken\n[1, 2]\n  {"b": 2}  \n'
    assert list(iter_json_lines(text)) == [{"a": 1}, {"b": 2}]


@pytest.mark.parametrize("value", ["gpt-6.2-sol", "gemini-4-neon-high", "opus", "claude:v1"])
def test_safe_tokens(value: str) -> None:
    assert safe_token(value, "model") == value


@pytest.mark.parametrize("value", ['x" --oss', "a b", "", "-flag", "x;y", "ü"])
def test_unsafe_tokens(value: str) -> None:
    with pytest.raises(ProviderError) as info:
        safe_token(value, "model")
    assert info.value.kind == "policy"


def test_agy_denied_actions_are_a_failure_not_an_empty_success() -> None:
    """Live 2026-12-13: a denied shell command made agy return '' with status SUCCESS."""
    stream = (
        '{"event":"result","result":{"status":"SUCCESS","response":"",'
        '"denied_actions":[{"action":"command","display_name":"Bash"}]}}\n'
    )
    result = ProcessResult(
        argv=("x",), returncode=0, stdout=stream.encode(), stderr=b"", duration_s=1.0
    )
    parsed = Antigravity(ProviderSettings()).parse_run(result, REQUEST)
    assert not parsed.ok
    assert parsed.error == "denied"
    assert "command" in (parsed.error_message or "")


def test_agy_denied_writer_is_a_warning_so_tests_decide() -> None:
    """Live 2026-12-15: agy cannot run shell commands under --sandbox on Windows, and
    often ends with an empty response; its file edits may still be on disk."""
    stream = (
        '{"event":"result","result":{"status":"SUCCESS","response":"",'
        '"denied_actions":[{"action":"command","display_name":"Bash"}]}}\n'
    )
    result = ProcessResult(
        argv=("x",), returncode=0, stdout=stream.encode(), stderr=b"", duration_s=1.0
    )
    request = TaskRequest(prompt="x", cwd=Path(), access="workspace-write")
    parsed = Antigravity(ProviderSettings()).parse_run(result, request)
    assert parsed.ok
    assert parsed.error is None
    assert parsed.warnings == ("agy was denied: command",)


def test_agy_write_mode_runs_commands_in_the_sandbox() -> None:
    from orchestra.providers.antigravity import WRITE_SETTINGS

    request = TaskRequest(prompt="x", cwd=Path(), access="workspace-write")
    args, _ = Antigravity(ProviderSettings()).build_run(request, Path())
    assert args[args.index("--mode") + 1] == "accept-edits"
    assert "--sandbox" in args
    assert json.loads(args[args.index("--settings") + 1]) == json.loads(WRITE_SETTINGS)
