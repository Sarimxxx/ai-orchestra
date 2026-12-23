"""Quota failures, command reuse, local Claude usage and zero-cost contracts."""

from __future__ import annotations

import asyncio
import io
import json
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from orchestra import autoroute, service
from orchestra.cli import _ask_yes, main
from orchestra.core import config
from orchestra.core.errors import ConfigError
from orchestra.core.models import QuotaSnapshot, QuotaWindow
from orchestra.core.state import StateStore
from orchestra.providers import Antigravity, ClaudeCode, Codex
from orchestra.providers.base import epoch_to_datetime
from tests.unit.test_providers_fake import make


def test_bad_usage_is_local_retried_and_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = make(Antigravity, "null-groups")
    probe = AsyncMock(wraps=agy.quota)
    monkeypatch.setattr(agy, "quota", probe)
    providers = {agy.name: agy, "codex": make(Codex)}
    with StateStore(tmp_path / "s.db") as store:
        router = asyncio.run(autoroute.make_router(config.Settings(), providers, store))
        assert probe.await_count == 2
        assert router.pools["codex", "codex"].state != "blocked"
        for slug in ("gemini", "claude"):
            assert router.pools[agy.name, agy.pool_of_model(slug)].state == "blocked"
    checks = asyncio.run(service.doctor(providers))
    assert any(c.provider == agy.name and c.status == "fail" for c in checks)
    assert any(c.provider == "codex" and c.name == "quota" for c in checks)


@pytest.mark.parametrize(("age", "usable"), [(840, True), (901, False), (-30, False)])
def test_quota_fallback_age(tmp_path: Path, age: int, usable: bool) -> None:
    provider = make(Codex, "quota")
    stamp = datetime.now(UTC) - timedelta(seconds=age)
    with StateStore(tmp_path / "s.db") as store:
        store.record_quota(
            QuotaSnapshot(
                provider="codex",
                pool="codex",
                observed_at=stamp,
                windows=(QuotaWindow(kind="weekly", used_fraction=0.1),),
                source="test",
            )
        )
        pools = asyncio.run(autoroute.pool_views(config.Settings(), {"codex": provider}, store))
        assert (pools["codex", "codex"].state != "blocked") is usable


def test_timestamps() -> None:
    assert epoch_to_datetime(1797180000000) == datetime.fromtimestamp(1797180000, UTC)
    assert epoch_to_datetime(10**80) is None
    assert epoch_to_datetime(True) is None


def test_one_read_even_with_parallel_routers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = make(Antigravity)
    probe = AsyncMock(wraps=agy.quota)
    monkeypatch.setattr(agy, "quota", probe)

    async def route() -> None:
        await asyncio.gather(
            *(autoroute.make_router(config.Settings(), {agy.name: agy}, store) for _ in range(3))
        )

    with StateStore(tmp_path / "s.db") as store:
        for _ in range(2):
            with service.command_quota():
                asyncio.run(route())
    assert probe.await_count == 2


def test_statusline_only_exports_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "usage file.json"
    config_dir = tmp_path / "config"
    config_dir.mkdir(exist_ok=True)
    text = f"[providers.claude_code]\nusage_file = '{path}'\n"
    (config_dir / "config.toml").write_text(text, encoding="utf8")
    window = {"used_percentage": 38, "resets_at": int(time.time()) + 600}
    data = {"rate_limits": {"five_hour": None, "seven_day": window}, "other": "private"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))
    assert main(["statusline"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 1
    payload = json.loads(path.read_text("utf8"))
    assert set(payload) == {"updated_at", "seven_day"}
    assert payload["seven_day"] == window
    provider = make(ClaudeCode, usage_file=path)
    [snap] = asyncio.run(provider.quota())
    assert [(w.kind, w.used_fraction) for w in snap.windows] == [("weekly", 0.38)]
    (tmp_path / ".orchestra.toml").write_text(text, encoding="utf8")
    with pytest.raises(ConfigError, match="usage_file"):
        config.load_config(cwd=tmp_path, config_dir=config_dir)


@pytest.mark.parametrize("case", ["", "{", "null", "old", "future", "reset", "missing"])
def test_unusable_hud_file(tmp_path: Path, case: str) -> None:
    path = tmp_path / "usage.json"
    now = int(time.time())
    window = {"used_percentage": 5, "resets_at": now + (-1 if case == "reset" else 60)}
    data = {
        "updated_at": now + {"old": -901, "future": 60}.get(case, 0),
        "five_hour": window if case != "missing" else None,
    }
    path.write_text(case if case in ("", "{", "null") else json.dumps(data), encoding="utf8")
    provider = make(ClaudeCode, usage_file=path)
    with StateStore(tmp_path / "s.db") as store:
        [view] = asyncio.run(service.collect_quota({provider.name: provider}, store))
        assert not view.fresh and view.snapshot is None


@pytest.mark.parametrize(("scenario", "code"), [("ok", 0), ("changed-shape", 1)])
def test_contracts(
    tmp_path: Path, scenario: str, code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "config" / "config.toml"
    path.parent.mkdir(exist_ok=True)
    exe = make(Antigravity, scenario).settings.executable
    path.write_text("[providers.antigravity]\nexecutable = " + json.dumps(exe), encoding="utf8")
    assert main(["doctor", "--contracts", "--provider", "antigravity", "--json"]) == code
    rows = json.loads(capsys.readouterr().out)
    assert any(row["name"] == "usage" for row in rows)
    if code:
        assert "remaining_fraction" in str(rows)


def test_confirm_uses_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(sys, "stdin", Terminal("yes\n"))
    assert _ask_yes("Continue?")
    output = capsys.readouterr()
    assert not output.out and "Continue?" in output.err


def test_paid_signals_survive_fallback(tmp_path: Path) -> None:
    with StateStore(tmp_path / "s.db") as store:
        asyncio.run(service.collect_quota({"antigravity": make(Antigravity, "credits")}, store))
        views = asyncio.run(
            service.collect_quota({"antigravity": make(Antigravity, "null-groups")}, store)
        )
        assert len(views) == 2 and all(v.paid and not v.fresh for v in views)


def test_two_statusline_writers(tmp_path: Path) -> None:
    from concurrent.futures import ProcessPoolExecutor

    from orchestra.providers.claude_code import write_usage

    path = tmp_path / "shared.json"
    reset = int(time.time()) + 300
    with ProcessPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(
                write_usage, path, {"five_hour": {"used_percentage": i, "resets_at": reset + i}}
            )
            for i in range(8)
        ]
        for future in futures:
            future.result()
    value = json.loads(path.read_text("utf8"))["five_hour"]
    assert value["resets_at"] == reset + value["used_percentage"]
    assert list(tmp_path.iterdir()) == [path]


def test_retry_recovers_from_unexpected_parser_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = make(Codex)
    response = asyncio.run(provider.quota_report())
    probe = AsyncMock(side_effect=[TypeError("changed schema"), response])
    monkeypatch.setattr(provider, "quota_report", probe)
    with StateStore(tmp_path / "s.db") as store:
        [view] = asyncio.run(service.collect_quota({"codex": provider}, store))
    assert probe.await_count == 2 and view.fresh and view.snapshot == response[0][0]


def test_allow_paid_keeps_unreadable_pool_available(tmp_path: Path) -> None:
    provider = make(Antigravity, "null-groups", allow_paid=True)
    settings = config.Settings.model_validate({"providers": {"antigravity": {"allow_paid": True}}})
    with StateStore(tmp_path / "s.db") as store:
        router = asyncio.run(autoroute.make_router(settings, {provider.name: provider}, store))
        assert router.decide("worker").chosen is not None


def test_doctor_contracts_never_use_task_or_credit_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.unit.test_providers_fake import fake_providers

    providers = fake_providers()
    for provider in providers.values():
        monkeypatch.setattr(provider, "run", AsyncMock(side_effect=AssertionError("agent call")))
        monkeypatch.setattr(
            provider, "quota_report", AsyncMock(side_effect=AssertionError("credits"))
        )
    checks = asyncio.run(service.doctor(providers, contracts=True))
    assert {c.provider for c in checks} == set(providers)
    assert all(c.status == "ok" for c in checks), checks


def test_statusline_bad_input_preserves_previous_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "usage.json"
    path.write_text("previous", encoding="utf8")
    cfg = tmp_path / "config" / "config.toml"
    cfg.parent.mkdir(exist_ok=True)
    cfg.write_text(f"[providers.claude_code]\nusage_file = '{path}'\n", encoding="utf8")
    for text in ("", "{", '{"rate_limits":null}', '{"rate_limits": {"five_hour":{}}}'):
        monkeypatch.setattr(sys, "stdin", io.StringIO(text))
        assert main(["statusline"]) == 2
        assert path.read_text("utf8") == "previous"


def _claude_at(used: float, age: timedelta) -> QuotaSnapshot:
    now = datetime.now(UTC)
    window = QuotaWindow(kind="5h", used_fraction=used, resets_at=now + timedelta(hours=2))
    return QuotaSnapshot(
        provider="claude-code",
        pool="claude",
        observed_at=now - age,
        windows=(window,),
        source="test",
    )


@pytest.mark.parametrize("with_file", [True, False])
def test_an_old_claude_reading_still_protects_the_reserve(tmp_path: Path, with_file: bool) -> None:
    """A stale usage file must not close Claude, nor make its last known use forgotten."""
    path = tmp_path / "usage.json"
    if with_file:
        old = {"updated_at": 1, "five_hour": {"used_percentage": 5, "resets_at": 2}}
        path.write_text(json.dumps(old), encoding="utf8")
    provider = make(ClaudeCode, usage_file=path if with_file else None)
    providers = {provider.name: provider}
    with StateStore(tmp_path / "s.db") as store:
        assert not asyncio.run(autoroute.pool_views(config.Settings(), providers, store))
        store.record_quota(_claude_at(0.7, timedelta(hours=1)))
        [pool] = asyncio.run(autoroute.pool_views(config.Settings(), providers, store)).values()
    assert pool.state == "blocked" and "kept for you" in pool.reason


def test_a_long_command_reads_the_quota_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex = make(Codex)
    probe = AsyncMock(wraps=codex.quota_report)
    monkeypatch.setattr(codex, "quota_report", probe)

    async def twice(store: StateStore) -> list[str]:
        states = []
        for _ in range(2):
            pools = await autoroute.pool_views(config.Settings(), {"codex": codex}, store)
            states.append(pools["codex", "codex"].state)
        return states

    with StateStore(tmp_path / "s.db") as store, service.command_quota():
        assert asyncio.run(twice(store)) == ["normal", "normal"] and probe.await_count == 1
        monkeypatch.setattr(service, "FRESH_FOR", timedelta(seconds=-1))
        asyncio.run(twice(store))
        assert probe.await_count == 3
        monkeypatch.undo()
    monkeypatch.setattr(codex, "quota_report", probe)
    with StateStore(tmp_path / "s.db") as store, service.command_quota():
        before = probe.await_count
        asyncio.run(twice(store))
        service.forget_quota("codex")
        asyncio.run(twice(store))
        assert probe.await_count == before + 2, "a limit was hit in between"


def test_contracts_try_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    from orchestra.providers import contracts

    codex = make(Codex)
    status = asyncio.run(codex.auth_status())
    probe = AsyncMock(side_effect=[OSError("busy"), status])
    monkeypatch.setattr(codex, "auth_status", probe)
    rows = {name: ok for name, ok, _ in asyncio.run(contracts.check(codex))}
    assert rows["status"] and probe.await_count == 2


def test_contracts_need_a_source_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from orchestra.core.errors import OrchestraError
    from orchestra.providers import contracts

    monkeypatch.setattr(contracts, "_FIXTURES", tmp_path / "gone")
    with pytest.raises(OrchestraError, match="source checkout"):
        asyncio.run(contracts.check(make(Codex)))
