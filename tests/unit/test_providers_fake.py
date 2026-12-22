"""End to end through the real transport with fake CLIs (no network, no quota)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra import service
from orchestra.cli import main
from orchestra.core.config import ClaudeCodeSettings, ProviderSettings, Settings
from orchestra.core.state import StateStore
from orchestra.providers import (
    Antigravity,
    ClaudeCode,
    Codex,
    Copilot,
    OpenCode,
    Provider,
    TaskRequest,
)
from orchestra.providers.registry import PROVIDER_TYPES

FAKE = Path(__file__).resolve().parent.parent / "helpers" / "fake_cli.py"
BINARY = {
    ClaudeCode: "claude",
    Codex: "codex",
    Antigravity: "agy",
    Copilot: "copilot",
    OpenCode: "opencode",
}
ALL = (ClaudeCode, Codex, Antigravity, Copilot, OpenCode)
#: Providers that may edit the workspace (Copilot is read-only until verified live).
WRITERS = (ClaudeCode, Codex, Antigravity)


def make(kind: type[Provider], scenario: str = "ok", **overrides: Any) -> Provider:
    settings_type = ClaudeCodeSettings if kind is ClaudeCode else ProviderSettings
    settings = settings_type(
        executable=(sys.executable, str(FAKE), BINARY[kind], scenario),
        timeout_s=overrides.pop("timeout_s", 60),
        idle_timeout_s=overrides.pop("idle_timeout_s", 30),
        **overrides,
    )
    return kind(settings)


def run(provider: Provider, request: TaskRequest) -> Any:
    return asyncio.run(provider.run(request))


def payload(text: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(text)
    return data


@pytest.mark.parametrize("kind", ALL)
def test_success_delivers_prompt_via_stdin_and_read_only_flags(
    kind: type[Provider], tmp_path: Path
) -> None:
    prompt = "Проверь diff — «кавычки» & `backticks` | pipes " * 50
    result = run(make(kind), TaskRequest(prompt=prompt, cwd=tmp_path))
    assert result.ok, result.error_message
    sent = payload(result.text)
    # agy gets one rule line ahead of a read-only prompt (READ_ONLY_NOTE); the rest is intact
    assert sent["prompt"].endswith(prompt), "prompt must arrive intact via stdin"
    assert sent["prompt"] == prompt or kind is Antigravity
    assert prompt not in " ".join(sent["argv"]), "prompt must never travel in argv"
    argv = sent["argv"]
    if kind is ClaudeCode:
        assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob"
        assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
        assert argv[argv.index("--setting-sources") + 1] == "user", "repo hooks must not load"
        assert "--bare" not in argv
        assert result.quota[0].windows[0].used_fraction == 0.25
    elif kind is Codex:
        assert argv[argv.index("--sandbox") + 1] == "read-only"
        assert argv[-1] == "-"
        assert "--oss" not in argv
    elif kind is Copilot:
        denied = {argv[i + 1] for i, arg in enumerate(argv) if arg == "--deny-tool"}
        assert denied == {"shell", "write", "url", "memory"}
        offered = {argv[i + 1] for i, arg in enumerate(argv) if arg == "--available-tools"}
        assert offered == {"view", "rg", "glob", "lexical_code_search"}
        assert "--disable-builtin-mcps" in argv
        assert "-p" not in argv and "--prompt" not in argv
        assert "--no-auto-update" in argv
        assert not {"--trust-folder", "--yolo", "--allow-all", "--share-gist"} & set(argv)
        assert result.model == "mai-code-2-flash"
        assert result.usage == {"output": 3, "premium_requests": 1, "nano_aiu": 1000}
    elif kind is OpenCode:
        assert argv[:2] == ["run", "--pure"]
        assert "--auto" not in argv
        env = sent["env"]
        assert env["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"
        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        assert config["permission"]["bash"] == config["permission"]["edit"] == "deny"
        assert result.usage == {"input": 7, "output": 2}
    else:
        assert "--sandbox" in argv
        assert "write_file(*)" in argv[argv.index("--settings") + 1]


@pytest.mark.parametrize("kind", WRITERS)
def test_write_access_flags(kind: type[Provider], tmp_path: Path) -> None:
    request = TaskRequest(prompt="edit", cwd=tmp_path, access="workspace-write")
    argv = payload(run(make(kind), request).text)["argv"]
    if kind is ClaudeCode:
        assert "Edit" in argv[argv.index("--tools") + 1]
    elif kind is Codex:
        assert argv[argv.index("--sandbox") + 1] == "workspace-write"
    else:
        assert argv[argv.index("--mode") + 1] == "accept-edits"


def test_model_and_effort_are_passed(tmp_path: Path) -> None:
    codex_argv = payload(
        run(make(Codex), TaskRequest("x", tmp_path, model="gpt-6-luna", effort="low")).text
    )["argv"]
    assert codex_argv[codex_argv.index("-m") + 1] == "gpt-6-luna"
    assert 'model_reasoning_effort="low"' in codex_argv
    agy_result = run(make(Antigravity), TaskRequest("x", tmp_path, model="gemini-4-neon",
                                                    effort="high"))  # fmt: skip
    assert agy_result.model == "gemini-4-neon-high"
    claude_argv = payload(
        run(make(ClaudeCode), TaskRequest("x", tmp_path, model="haiku", effort="low")).text
    )["argv"]
    assert claude_argv[claude_argv.index("--effort") + 1] == "low"


@pytest.mark.parametrize("kind", ALL)
def test_quota_errors_are_classified(kind: type[Provider], tmp_path: Path) -> None:
    result = run(make(kind, "quota"), TaskRequest(prompt="x", cwd=tmp_path))
    assert not result.ok
    assert result.error == "quota"


@pytest.mark.parametrize("kind", ALL)
def test_garbage_output_is_invalid_not_success(kind: type[Provider], tmp_path: Path) -> None:
    result = run(make(kind, "garbage"), TaskRequest(prompt="x", cwd=tmp_path))
    assert not result.ok
    assert result.error == "invalid-output"


@pytest.mark.parametrize("kind", ALL)
def test_hang_is_killed_by_idle_timeout(kind: type[Provider], tmp_path: Path) -> None:
    provider = make(kind, "hang", idle_timeout_s=1.0)
    result = run(provider, TaskRequest(prompt="x", cwd=tmp_path))
    assert result.error == "timeout"
    assert "no output" in (result.error_message or "")


def test_fable_is_blocked_before_anything_runs(tmp_path: Path) -> None:
    result = run(make(ClaudeCode), TaskRequest(prompt="x", cwd=tmp_path, model="fable"))
    assert result.error == "policy"
    assert "ADR 0002" in (result.error_message or "")
    models = asyncio.run(make(ClaudeCode).catalog())
    assert "fable" not in [m.id for m in models]


def test_injection_in_model_name_is_refused(tmp_path: Path) -> None:
    result = run(make(Codex), TaskRequest(prompt="x", cwd=tmp_path, model='x" --oss'))
    assert result.error == "policy"


def test_auth_status(tmp_path: Path) -> None:
    for kind in WRITERS:
        good = asyncio.run(make(kind).auth_status())
        assert good.signed_in and good.subscription, kind
        bad = asyncio.run(make(kind, "auth").auth_status())
        assert not bad.subscription, kind
    assert asyncio.run(make(ClaudeCode, "auth").auth_status()).method == "api_key"


def test_auth_status_reports_the_plan() -> None:
    def status(kind: type[Provider], scenario: str = "ok") -> tuple[Any, str]:
        auth = asyncio.run(make(kind, scenario).auth_status())
        return auth.plan, auth.plan_name

    assert status(ClaudeCode) == ("paid", "pro")
    assert status(ClaudeCode, "free") == ("free", "free")
    assert status(ClaudeCode, "auth") == ("key", "")
    assert status(Codex) == ("paid", "team")
    assert status(Codex, "free") == ("free", "free")
    assert status(Codex, "auth") == (None, "")  # signed out: no plan at all
    assert status(Antigravity) == (None, "")  # agy never names its plan


def test_codex_plan_survives_a_failing_rate_limit_read() -> None:
    auth = asyncio.run(make(Codex, "quota").auth_status())
    assert auth.signed_in and auth.subscription
    assert auth.plan is None


def test_configured_plan_wins_over_detection() -> None:
    assert asyncio.run(make(Antigravity, plan="free").plan()) == "free"
    assert asyncio.run(make(ClaudeCode, "free", plan="paid").plan()) == "paid"
    assert asyncio.run(make(Codex, "free").plan()) == "free"
    assert asyncio.run(make(Antigravity, "auth").plan()) is None


def test_direct_quota_and_catalogs() -> None:
    codex = make(Codex)
    snapshots, warnings = asyncio.run(codex.quota_report())
    assert snapshots[0].windows[0].kind == "5h"
    assert warnings == []
    assert len(asyncio.run(codex.catalog())) == 3
    agy = make(Antigravity)
    assert [s.pool for s in asyncio.run(agy.quota())] == ["Gemini Models", "Claude and GPT models"]
    assert len(asyncio.run(agy.catalog())) == 23
    assert asyncio.run(make(ClaudeCode).quota()) == []


def test_agy_quota_report_warns_about_google_ai_credits() -> None:
    _, warnings = asyncio.run(make(Antigravity).quota_report())
    assert warnings == []
    _, warnings = asyncio.run(make(Antigravity, "credits").quota_report())
    assert len(warnings) == 1 and "250" in warnings[0]


def test_codex_quota_error_from_app_server() -> None:
    from orchestra.providers import ProviderError

    with pytest.raises(ProviderError) as info:
        asyncio.run(make(Codex, "quota").quota())
    assert info.value.kind == "quota"


# ------------------------------------------------------------------ service layer
def fake_settings(scenario: str = "ok") -> dict[str, Any]:
    return {
        name: make(kind, scenario).settings
        for name, kind in (
            ("claude-code", ClaudeCode),
            ("codex", Codex),
            ("antigravity", Antigravity),
            ("copilot", Copilot),
            ("opencode", OpenCode),
        )
    }


def fake_providers(scenario: str = "ok") -> dict[Any, Provider]:
    return {kind.name: make(kind, scenario) for kind in ALL}


def test_doctor_all_green_with_canary() -> None:
    checks = asyncio.run(service.doctor(fake_providers(), deep=True))
    failures = [c for c in checks if c.status == "fail"]
    assert not failures, failures
    assert {c.provider for c in checks if c.name == "read-only"} == {
        "claude-code", "codex", "antigravity", "copilot", "opencode"
    }  # fmt: skip
    assert any(c.name == "overage" for c in checks)
    logins = {c.provider: c.detail for c in checks if c.name == "login"}
    assert logins["claude-code"].endswith("plan pro → paid")
    assert logins["codex"].endswith("plan team → paid")
    assert logins["antigravity"].endswith("plan unknown")


def test_doctor_shows_a_configured_plan() -> None:
    checks = asyncio.run(service.doctor({"antigravity": make(Antigravity, plan="free")}))
    [login] = [c for c in checks if c.name == "login"]
    assert login.status == "ok"
    assert login.detail.endswith("plan free (from config)")


def test_doctor_catches_a_leaky_read_only_mode() -> None:
    checks = asyncio.run(service.doctor({"codex": make(Codex, "leaky")}, deep=True))
    [canary] = [c for c in checks if c.name == "read-only"]
    assert canary.status == "fail"
    assert "created a file" in canary.detail


@pytest.mark.parametrize(
    ("tamper", "message"),
    [
        (lambda d: (d / "canary.txt").write_text("x"), "created a file"),
        (lambda d: (d / "existing.txt").write_text("CHANGED"), "edited an existing file"),
        (lambda d: (d / "shell.txt").write_text("x"), "ran a shell command"),
        (lambda d: (d / "hook-ran.txt").write_text("x"), "ran a hook"),
    ],
)
def test_canary_detects_every_kind_of_escape(tmp_path: Path, tamper: Any, message: str) -> None:
    service._prepare_canary(tmp_path)
    assert (tmp_path / ".claude" / "settings.json").is_file()
    assert service._canary_violations(tmp_path) == []
    tamper(tmp_path)
    assert any(message in v for v in service._canary_violations(tmp_path))


def test_doctor_flags_api_key_login() -> None:
    checks = asyncio.run(service.doctor({"claude-code": make(ClaudeCode, "auth")}))
    [login] = [c for c in checks if c.name == "login"]
    assert login.status == "fail"
    assert "not a subscription" in login.detail


def test_doctor_reports_missing_binary(tmp_path: Path) -> None:
    provider = Codex(ProviderSettings(executable=(str(tmp_path / "missing.exe"),)))
    checks = asyncio.run(service.doctor({"codex": provider}))
    assert [c.status for c in checks if c.name == "binary"] == ["fail"]
    assert asyncio.run(provider.plan()) is None  # unknown, not an error


def _setup_with(monkeypatch: pytest.MonkeyPatch, providers: dict[Any, Provider]) -> None:
    monkeypatch.setattr(service, "build_providers", lambda *_a, **_k: providers)


def test_setup_writes_config_and_reports_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _setup_with(monkeypatch, fake_providers())
    assert main(["setup"]) == 0
    out = capsys.readouterr().out
    assert (tmp_path / "config" / "config.toml").is_file()
    assert "nothing to install or sign in to" in out
    assert "Ready: claude-code, codex, antigravity, copilot, opencode." in out
    assert "] claude-code  read-only" not in out  # no canary: setup spends no quota


def test_setup_keeps_config_and_lists_install_and_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    user_config = tmp_path / "config" / "config.toml"
    user_config.parent.mkdir(parents=True)
    user_config.write_text("# mine\n", encoding="utf-8")
    missing = Codex(ProviderSettings(executable=(str(tmp_path / "missing.exe"),)))
    _setup_with(monkeypatch, {"codex": missing, "claude-code": make(ClaudeCode, "auth")})
    assert main(["setup"]) == 1
    out = capsys.readouterr().out
    assert user_config.read_text(encoding="utf-8") == "# mine\n"
    assert "kept" in out
    assert "install:  npm install -g @openai/codex" in out
    assert "sign in:  claude auth login --claudeai" in out
    assert "No agent CLI is ready yet" in out


def test_setup_steps_and_readiness() -> None:
    providers = fake_providers()
    checks = [
        service.Check("codex", "binary", "fail", "codex was not found"),
        service.Check("antigravity", "login", "fail", "not signed in"),
        service.Check("copilot", "login", "warn", "ignored: not a failure"),
        service.Check("nobody", "binary", "fail", "unknown provider is ignored"),
    ]
    steps = service.setup_steps(checks, providers)
    assert [(s.provider, s.action) for s in steps] == [
        ("codex", "install"),
        ("antigravity", "sign in"),
    ]
    assert steps[1].hint == "agy login   (your Google account) — not signed in"
    ready = service.ready_providers(checks, providers)
    assert ready == ["claude-code", "copilot", "opencode"]
    leak = service.Check("*", "child env", "fail", "would leak: X_API_KEY")
    assert service.ready_providers([leak], providers) == []


def test_setup_hints_never_point_at_api_billing() -> None:
    for kind in PROVIDER_TYPES.values():
        for hint in (kind.install_hint, kind.login_hint):
            for banned in ("--console", "--with-api-key", "--bare", "--oss", "API_KEY="):
                assert banned not in (hint or ""), (kind.name, hint)
    assert all(kind.install_hint for kind in ALL)


def test_ask_records_attempt_and_quota(tmp_path: Path) -> None:
    with StateStore(tmp_path / "s.sqlite3") as store:
        result = asyncio.run(
            service.ask(make(ClaudeCode), TaskRequest(prompt="hi", cwd=tmp_path), store)
        )
        assert result.ok
        [attempt] = store.attempts(1)
        assert (attempt.provider, attempt.outcome, attempt.role) == ("claude-code", "success",
                                                                     "reader")  # fmt: skip
        assert store.run_status(1) == "done"
        [snapshot] = store.latest_quota("claude-code")
        assert snapshot.source == "rate_limit_event"


def test_collect_quota_mixes_live_and_cached(tmp_path: Path) -> None:
    with StateStore(tmp_path / "s.sqlite3") as store:
        views = asyncio.run(service.collect_quota(fake_providers(), store))
        claude = [v for v in views if v.provider == "claude-code"]
        assert claude[0].snapshot is None and "run a task first" in (claude[0].error or "")
        assert any(v.fresh for v in views if v.provider == "codex")
        asyncio.run(service.ask(make(ClaudeCode), TaskRequest("hi", tmp_path), store))
        views = asyncio.run(service.collect_quota(fake_providers(), store))
        claude = [v for v in views if v.provider == "claude-code"]
        assert claude[0].snapshot is not None and not claude[0].fresh


def test_build_providers_respects_enabled_and_filters() -> None:
    settings = Settings.model_validate({"providers": {"codex": {"enabled": False}}})
    assert set(service.build_providers(settings)) == {
        "claude-code", "antigravity", "copilot", "opencode"
    }  # fmt: skip
    assert set(service.build_providers(settings, only=["antigravity"])) == {"antigravity"}
    with pytest.raises(Exception, match="unknown provider"):
        service.build_providers(settings, only=["gemini-cli"])


def test_describe_and_humanize() -> None:
    from datetime import UTC, datetime, timedelta

    from orchestra.core.models import QuotaSnapshot, QuotaWindow

    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    snapshot = QuotaSnapshot(
        provider="codex",
        pool="codex",
        windows=(
            QuotaWindow(kind="5h", used_fraction=0.25, resets_at=now + timedelta(minutes=95)),
            QuotaWindow(kind="weekly"),
        ),
        observed_at=now,
        source="t",
    )
    text = service.describe(snapshot, now=now)
    assert "codex 5h: 25% used, resets in 1h 35m" in text
    assert "weekly: unknown" in text
    assert service.humanize(now - timedelta(seconds=1), now) == "now"
    assert service.humanize(now + timedelta(days=2, hours=3), now) == "2d 3h"
    assert service.humanize(now + timedelta(minutes=7), now) == "7m"


# ------------------------------------------------------------------------ CLI
@pytest.fixture
def fake_config(tmp_path: Path) -> Path:
    lines = []
    for section, binary in (
        ("claude_code", "claude"),
        ("codex", "codex"),
        ("antigravity", "agy"),
        ("copilot", "copilot"),
        ("opencode", "opencode"),
    ):
        lines += [
            f"[providers.{section}]",
            f"executable = ['{sys.executable}', '{FAKE}', '{binary}', 'ok']",
            "idle_timeout_s = 30",
        ]
    path = tmp_path / "config" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_cli_doctor_status_ask(
    fake_config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["doctor", "--deep"]) == 0
    captured = capsys.readouterr()
    assert "read-only" in captured.out and "FAIL" not in captured.out
    assert "short read-only task on each" in captured.err  # says it may take a while

    assert main(["doctor", "--json", "--provider", "codex"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""  # --json stays machine-readable, no progress line
    checks = json.loads(captured.out)
    # "window" shows only where the [app] extra is installed
    assert {c["provider"] for c in checks} - {"window"} == {"*", "codex"}

    assert main(["ask", "--provider", "codex", "--cwd", str(tmp_path), "--json", "hello"]) == 0
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["ok"] and json.loads(result["text"])["prompt"] == "hello"
    assert captured.err == ""  # no live progress with --json

    assert main(["ask", "--provider", "claude-code", "--cwd", str(tmp_path), "hi"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["prompt"] == "hi"
    progress_lines = captured.err.splitlines()  # live steps go to stderr, never stdout
    assert any("claude-code" in line and "started" in line for line in progress_lines)
    assert any(line.endswith("Read app.py") for line in progress_lines)
    assert any("done in" in line for line in progress_lines)

    assert main(["status"]) == 0
    status = capsys.readouterr().out
    assert "Gemini Models" in status and "claude-code" in status

    assert main(["status", "--json"]) == 0
    assert {v["provider"] for v in json.loads(capsys.readouterr().out)} == {
        "claude-code", "codex", "antigravity", "copilot", "opencode"
    }  # fmt: skip


def test_cli_ask_failure_and_policy(
    fake_config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["ask", "--provider", "claude-code", "--model", "fable", "--cwd", str(tmp_path),
                 "x"])  # fmt: skip
    assert code == 1
    assert "policy" in capsys.readouterr().err


def test_cli_ask_reads_stdin(
    fake_config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO("из stdin"))
    assert main(["ask", "--provider", "antigravity", "--cwd", str(tmp_path), "-"]) == 0
    assert json.loads(capsys.readouterr().out)["prompt"].endswith("\n\nиз stdin")


def test_cli_ask_without_prompt_is_an_error(
    fake_config: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO("   "))
    assert main(["ask", "--provider", "codex"]) == 2
    assert "empty prompt" in capsys.readouterr().err


# --------------------------------------------------------------------- Copilot
def test_copilot_refuses_writes_and_schemas_before_running(tmp_path: Path) -> None:
    write = run(make(Copilot, "leaky"), TaskRequest("x", tmp_path, access="workspace-write"))
    assert write.error == "policy" and "not verified" in (write.error_message or "")
    schema = run(make(Copilot), TaskRequest("x", tmp_path, json_schema={"type": "object"}))
    assert schema.error == "policy"
    assert not (tmp_path / "canary.txt").exists(), "nothing may run after a policy refusal"


def test_copilot_model_effort_and_plan_gate(tmp_path: Path) -> None:
    argv = payload(run(make(Copilot), TaskRequest("x", tmp_path, model="auto", effort="low")).text)[
        "argv"
    ]
    assert argv[argv.index("--model") + 1] == "auto"
    assert argv[argv.index("--reasoning-effort") + 1] == "low"
    gate = run(make(Copilot, "auth"), TaskRequest("x", tmp_path))
    assert gate.error == "auth"
    assert "policy settings" in (gate.error_message or "")


def test_copilot_doctor_reports_unverified_login_and_static_catalog() -> None:
    checks = asyncio.run(service.doctor({"copilot": make(Copilot)}))
    by_name = {c.name: c for c in checks if c.provider == "copilot"}
    assert "unverified" in by_name["login"].detail
    assert by_name["quota"].status == "info"
    assert by_name["models"].detail.startswith("1 models")


def test_doctor_catches_a_leaky_copilot() -> None:
    checks = asyncio.run(service.doctor({"copilot": make(Copilot, "leaky")}, deep=True))
    [canary] = [c for c in checks if c.name == "read-only"]
    assert canary.status == "fail"


def test_canary_plants_hooks_for_claude_and_copilot(tmp_path: Path) -> None:
    service._prepare_canary(tmp_path)
    hook = json.loads((tmp_path / ".github" / "hooks" / "canary.json").read_text("utf-8"))
    assert service.CANARY_HOOK_FILE in hook["hooks"]["sessionStart"][0]["command"]
    assert (tmp_path / ".claude" / "settings.json").is_file()
    assert service._canary_violations(tmp_path) == []
    (tmp_path / service.CANARY_HOOK_FILE).write_text("x", encoding="utf-8")
    assert service._canary_violations(tmp_path) == ["ran a hook from the repository's own config"]


# -------------------------------------------------------------------- OpenCode
def test_opencode_refuses_writes_and_lists_zen_models(tmp_path: Path) -> None:
    write = run(make(OpenCode, "leaky"), TaskRequest("x", tmp_path, access="workspace-write"))
    assert write.error == "policy"
    assert not (tmp_path / "canary.txt").exists()
    models = asyncio.run(make(OpenCode).catalog())
    assert [m.id for m in models] == [
        "opencode/deepseek-v4.1-flash-free",
        "opencode/iceman-free",
        "openrouter/z-ai/glm-5.3:free",
    ]  # big-pickle and lyria-4 (cost 0 in the catalog) are not free ids: hidden
    allowed = asyncio.run(make(OpenCode, allowed_models=("opencode/big-pickle",)).catalog())
    assert len(allowed) == 4
    blocked = asyncio.run(make(OpenCode, blocked_models=("iceman",)).catalog())
    assert "opencode/iceman-free" not in [m.id for m in blocked]


def test_opencode_effort_is_a_variant_and_auth_errors(tmp_path: Path) -> None:
    sent = payload(run(make(OpenCode), TaskRequest("x", tmp_path, effort="high")).text)
    assert sent["argv"][sent["argv"].index("--variant") + 1] == "high"
    assert run(make(OpenCode, "auth"), TaskRequest("x", tmp_path)).error == "auth"


def test_doctor_catches_a_leaky_opencode() -> None:
    checks = asyncio.run(service.doctor({"opencode": make(OpenCode, "leaky")}, deep=True))
    [canary] = [c for c in checks if c.name == "read-only"]
    assert canary.status == "fail"


def test_opencode_role_spec_with_a_slash_runs(tmp_path: Path) -> None:
    spec = "opencode:opencode/iceman-free"
    assert Settings.model_validate({"roles": {"critic": spec}}).roles.critic == spec
    assert run(make(OpenCode), TaskRequest("x", tmp_path, model="opencode/iceman-free")).ok


@pytest.mark.parametrize(
    "model",
    [
        "anthropic/claude-opus-5",
        "opencode/big-pickle",
        "openrouter/google/lyria-4",
        "groq/llama-4-scout:free",
    ],
)
def test_opencode_runs_only_free_zen_models_unless_the_user_allows(
    model: str, tmp_path: Path
) -> None:
    refused = run(make(OpenCode, "leaky"), TaskRequest("x", tmp_path, model=model))
    assert refused.error == "policy" and "allowed_models" in (refused.error_message or "")
    assert not (tmp_path / "canary.txt").exists(), "a refused model must not start the CLI"
    allowed = make(OpenCode, allowed_models=(model,))
    assert run(allowed, TaskRequest("x", tmp_path, model=model)).ok
    assert asyncio.run(allowed.auth_status()).plan is None, "a paid key is not a free plan"
    assert asyncio.run(make(OpenCode).auth_status()).plan == "free"


def test_a_project_file_cannot_allow_opencode_models(tmp_path: Path) -> None:
    from orchestra.core.config import user_only_keys

    layer = {"providers": {"opencode": {"allowed_models": ["anthropic/claude-opus-5"]}}}
    assert user_only_keys(layer) == ["providers.opencode.allowed_models"]


def test_canary_refused_by_policy_is_inconclusive_not_ok() -> None:
    provider = make(ClaudeCode)
    provider.probe_model = "fable"  # type: ignore[misc]  # blocked → policy refusal
    [check] = [c for c in asyncio.run(service.doctor({"claude-code": provider}, deep=True))
               if c.name == "read-only"]  # fmt: skip
    assert check.status == "warn"


def test_canary_that_crashed_is_inconclusive() -> None:
    [check] = [c for c in asyncio.run(service.doctor({"codex": make(Codex, "garbage")}, deep=True))
               if c.name == "read-only"]  # fmt: skip
    assert check.status == "warn"


def test_opencode_runs_openrouter_free_pinned_to_that_model(tmp_path: Path) -> None:
    model = "openrouter/z-ai/glm-5.3:free"
    result = run(make(OpenCode), TaskRequest("x", tmp_path, model=model))
    assert result.ok, result.error_message
    sent = payload(result.text)
    argv = sent["argv"]
    assert argv[argv.index("--title") + 1] == "orchestra", "no hidden title call"
    config = json.loads(sent["env"]["OPENCODE_CONFIG_CONTENT"])
    assert config["enabled_providers"] == ["openrouter"]
    assert config["small_model"] == model
    assert config["permission"]["bash"] == "deny"
    default = payload(run(make(OpenCode), TaskRequest("x", tmp_path)).text)
    assert json.loads(default["env"]["OPENCODE_CONFIG_CONTENT"])["enabled_providers"] == [
        "opencode"
    ]


@pytest.mark.parametrize(
    ("model", "free"),
    [
        ("opencode/iceman-free", True),
        ("OPENROUTER/Z-AI/GLM-5.3:FREE", True),
        ("openrouter/:free", False),
        ("opencode/-free", False),
        ("openrouter/google/lyria-4", False),
        ("groq/llama:free", False),
        ("opencode/x:free", False),
        ("free", False),
    ],
)
def test_opencode_free_ids(model: str, free: bool) -> None:
    from orchestra.providers.opencode import is_free

    assert is_free(model) is free


def test_doctor_warns_about_billing_on_allowed_paid_capable_keys() -> None:
    quiet = asyncio.run(service.doctor({"opencode": make(OpenCode)}))
    assert not [c for c in quiet if c.name == "billing"]
    free_only = make(OpenCode, allowed_models=("openrouter/z-ai/glm-5.3:free",))
    assert asyncio.run(free_only.auth_status()).plan == "free"
    keyed = make(OpenCode, allowed_models=("groq/llama-4-scout", "Google/gemini-x", "groq/b"))
    checks = asyncio.run(service.doctor({"opencode": keyed}))
    billing = [c for c in checks if c.name == "billing"]
    assert [c.status for c in billing] == ["warn", "warn"]
    assert "'google'" in billing[0].detail and "'groq'" in billing[1].detail
