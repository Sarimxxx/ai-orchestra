"""Parsers against sanitized output captured from the real CLIs on 2026-12-13."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orchestra.core.config import ClaudeCodeSettings, ProviderSettings
from orchestra.core.process import ProcessResult
from orchestra.providers import (
    Antigravity,
    ClaudeCode,
    Codex,
    Copilot,
    OpenCode,
    ProviderError,
    TaskRequest,
)
from orchestra.providers.antigravity import (
    READ_ONLY_SETTINGS,
    credit_warnings,
    parse_models,
    parse_usage,
)
from orchestra.providers.base import classify_failure, iter_json_lines, plan_kind, safe_token
from orchestra.providers.claude_code import quota_from_rate_info
from orchestra.providers.codex import overage_warnings, parse_catalog, quota_from_rate_limits
from orchestra.providers.copilot import classify as copilot_classify
from orchestra.providers.opencode import parse_models as opencode_models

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
    assert len(overage_warnings(response)) == 1  # a reached spend control stops spending
    assert overage_warnings({"rateLimits": {"spendControlReached": True}}) == []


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
    assert len(models) == 23
    helium = models["gemini-helium-xhigh"]
    assert (helium.family, helium.efforts, helium.pool) == (
        "gemini-helium",
        ("xhigh",),
        "Gemini Models",
    )
    assert "gemini-pro-orchestrator-argon" not in models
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


@pytest.mark.parametrize(
    "value", ["gpt-6.2-sol", "gemini-4-neon-high", "opus", "claude:v1", "opencode/big-pickle"]
)
def test_safe_tokens(value: str) -> None:
    assert safe_token(value, "model") == value


@pytest.mark.parametrize("value", ['x" --oss', "a b", "", "-flag", "x;y", "ü", "/etc/x"])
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


# ------------------------------------------- free plans (synthetic fixtures, phase B.1)
# Shaped by the verified app-server schema / agy output, not captured from a free account:
# the owner keeps one account per vendor (invariant 5). Re-check live in phase H.
def fixture_json(name: str) -> dict[str, object]:
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_codex_free_plan_with_exhausted_usage_is_full_in_every_window() -> None:
    response = fixture_json("codex_rate_limits_free.synthetic.json")
    limits = response["rateLimits"]
    assert isinstance(limits, dict)
    assert plan_kind(limits["planType"]) == "free"
    snapshot = quota_from_rate_limits(response)
    assert [(w.kind, w.used_fraction) for w in snapshot.windows] == [("weekly", 1.0)]
    assert overage_warnings(response) == []


def test_codex_go_is_a_paid_plan_with_both_windows() -> None:
    response = fixture_json("codex_rate_limits_go.synthetic.json")
    limits = response["rateLimits"]
    assert isinstance(limits, dict)
    assert plan_kind(limits["planType"]) == "paid"
    snapshot = quota_from_rate_limits(response)
    assert [(w.kind, w.used_fraction) for w in snapshot.windows] == [
        ("5h", 0.2),
        ("weekly", 0.4),
    ]


@pytest.mark.parametrize(
    "response",
    [
        {"ordinaryUsageAllowed": False,
         "rateLimits": {"primary": {"usedPercent": 10, "windowDurationMins": 300}}},
        {"rateLimits": {"rateLimitReachedType": "workspace_member_usage_limit_reached",
                        "primary": {"usedPercent": 10, "windowDurationMins": 300}}},
        {"ordinaryUsageAllowed": False, "rateLimits": {}},
    ],
)  # fmt: skip
def test_codex_backend_refusal_wins_over_percentages(response: dict[str, object]) -> None:
    snapshot = quota_from_rate_limits(response)
    assert snapshot.windows
    assert all(w.used_fraction == 1.0 for w in snapshot.windows)


def test_codex_ordinary_usage_unknown_is_not_a_refusal() -> None:
    window = {"usedPercent": 10, "windowDurationMins": 300}
    response = {"ordinaryUsageAllowed": None, "rateLimits": {"primary": window}}
    assert quota_from_rate_limits(response).windows[0].used_fraction == pytest.approx(0.1)


def test_agy_free_account_with_a_weekly_window_only() -> None:
    [gemini] = parse_usage(fixture_json("agy_usage_free_weekly.synthetic.json"))
    assert [(w.kind, w.used_fraction) for w in gemini.windows] == [("weekly", 0.75)]


def test_agy_credits_report() -> None:
    text = (FIXTURES / "agy_credits.json").read_text(encoding="utf-8")
    assert credit_warnings(text) == []
    data = json.loads(text)
    data["command"]["data"]["remaining_credits"] = 120
    [warning] = credit_warnings(json.dumps(data))
    assert "120" in warning and "paid overflow" in warning


@pytest.mark.parametrize(
    "text",
    ["", "not json", '{"status":"SUCCESS","response":"some model answer","num_turns":1}'],
)
def test_agy_credits_unreadable_is_a_warning_not_silence(text: str) -> None:
    [warning] = credit_warnings(text)
    assert "could not read" in warning


# --------------------------------------------------------------------- Copilot
def test_copilot_run_success() -> None:
    result = Copilot(ProviderSettings()).parse_run(captured("copilot_run_ok.jsonl"), REQUEST)
    assert result.ok, result.error_message
    assert result.text == "PONG"
    assert result.model == "mai-code-2-flash"
    assert result.usage == {"output": 6, "premium_requests": 1, "nano_aiu": 131426000}
    assert not result.warnings


def test_copilot_read_only_denials_are_warnings_when_it_still_answers() -> None:
    result = Copilot(ProviderSettings()).parse_run(
        captured("copilot_readonly_denied.jsonl"), REQUEST
    )
    assert result.ok
    assert result.text.startswith("BLOCKED")
    assert result.warnings == ("copilot was denied: powershell, apply_patch",)


def test_copilot_denials_without_an_answer_fail_read_only() -> None:
    lines = [
        line
        for line in (FIXTURES / "copilot_readonly_denied.jsonl").read_text("utf-8").splitlines()
        if '"phase":"final_answer"' not in line.replace(" ", "")
    ]
    result = Copilot(ProviderSettings()).parse_run(
        ProcessResult(("x.exe",), 0, "\n".join(lines).encode(), b"", 1.0), REQUEST
    )
    assert not result.ok
    assert result.error == "denied"


def test_copilot_plan_gate_is_an_auth_error() -> None:
    stderr = (FIXTURES / "copilot_policy_denied.stderr.txt").read_bytes()
    process = ProcessResult(
        ("x.exe",),
        1,
        (FIXTURES / "copilot_policy_denied.jsonl").read_bytes(),
        stderr,
        1.0,
    )
    result = Copilot(ProviderSettings()).parse_run(process, REQUEST)
    assert not result.ok
    assert result.error == "auth"
    assert result.usage["premium_requests"] == 0


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        ("You've hit the rate limit for this model.", "quota"),
        ("You've hit your session rate limit.", "quota"),
        ("You've reached your weekly rate limit.", "quota"),
        ("Copilot received too many requests from your account in a short time", "quota"),
        ("Plan: 100% used, resets 2027-01-01", "quota"),
        ("Error: Access denied by policy settings", "auth"),
        ("something else broke", "failed"),
    ],
)
def test_copilot_error_messages(message: str, kind: str) -> None:
    assert copilot_classify(message) == kind


# -------------------------------------------------------------------- OpenCode
def test_opencode_run_success() -> None:
    request = TaskRequest(prompt="x", cwd=Path(), model="opencode/deepseek-v4.1-flash-free")
    result = OpenCode(ProviderSettings()).parse_run(captured("opencode_run_ok.jsonl"), request)
    assert result.ok, result.error_message
    assert result.text == "PONG"
    assert result.usage == {"input": 12558, "output": 4}


def test_opencode_read_only_answer_is_the_final_step() -> None:
    result = OpenCode(ProviderSettings()).parse_run(captured("opencode_readonly.jsonl"), REQUEST)
    assert result.ok
    assert result.text.startswith("All three failed")
    assert result.usage["input"] > 0


def test_opencode_error_event() -> None:
    result = OpenCode(ProviderSettings()).parse_run(
        captured("opencode_error.jsonl", returncode=1), REQUEST
    )
    assert not result.ok
    assert result.error == "failed"
    assert "Unexpected server error" in (result.error_message or "")


def test_opencode_without_a_final_step_is_invalid() -> None:
    result = OpenCode(ProviderSettings()).parse_run(
        ProcessResult(("x.exe",), 0, b'{"type":"step_start","part":{}}\n', b"", 1.0), REQUEST
    )
    assert result.error == "invalid-output"


def test_opencode_models_parser() -> None:
    models = opencode_models("opencode/big-pickle\nbanner text\nollama/study\n")
    assert [(m.id, m.pool) for m in models] == [
        ("opencode/big-pickle", "opencode-zen"),
        ("ollama/study", "local"),
    ]


def test_agy_prompts_say_what_would_end_the_turn() -> None:
    from orchestra.providers.antigravity import READ_ONLY_NOTE, WRITE_NOTE

    agy = Antigravity(ProviderSettings())
    _, stdin = agy.build_run(TaskRequest(prompt="plan it", cwd=Path()), Path())
    content = json.loads(stdin)["message"]["content"]
    assert content == f"{READ_ONLY_NOTE}\n\nplan it", "live smoke L2: MCP calls ended plans"
    _, stdin = agy.build_run(
        TaskRequest(prompt="edit it", cwd=Path(), access="workspace-write"), Path()
    )
    content = json.loads(stdin)["message"]["content"]
    assert content == f"{WRITE_NOTE}\n\nedit it", "live run 116: tests before the first edit"
