"""Paid usage per vendor, off by default; Codex reserve; Copilot credit ceiling (G1, G2, G9)."""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from orchestra import service
from orchestra.core import config
from orchestra.core.config import ProviderSettings, Routing, Settings
from orchestra.core.errors import ConfigError
from orchestra.core.models import QuotaSnapshot, QuotaWindow
from orchestra.core.state import StateStore
from orchestra.providers import Copilot, TaskRequest
from orchestra.routing.pools import assess

NOW = datetime(2026, 12, 17, tzinfo=UTC)
PAID = ("Google AI credits available (40)",)


def snap(provider: str, used_5h: float, pool: str = "default") -> QuotaSnapshot:
    window = QuotaWindow(kind="5h", used_fraction=used_5h, resets_at=NOW + timedelta(hours=2))
    return QuotaSnapshot(provider=provider, pool=pool, windows=(window,), source="test")


def test_paid_credits_block_a_pool_while_paid_usage_is_off() -> None:
    view = assess("antigravity", "gemini", snap("antigravity", 0.1), Routing(), paid=PAID, now=NOW)
    assert view.state == "blocked"
    assert "paid usage is off" in view.reason and "allow_paid = true" in view.reason
    # without quota data too: the account could still overflow
    assert assess("antigravity", "g", None, Routing(), paid=PAID).state == "blocked"


def test_allowed_paid_usage_keeps_an_exhausted_pool_usable() -> None:
    full = snap("codex", 0.99)
    assert assess("codex", "p", full, Routing(), now=NOW).state == "blocked"
    view = assess("codex", "p", full, Routing(), allow_paid=True, paid=PAID, now=NOW)
    assert (view.state, view.reason) == ("save", "5-hour window 99% used; paid usage allowed")


def test_paid_usage_never_tops_up_the_users_budget_or_reserve() -> None:
    budget = assess(
        "codex", "p", snap("codex", 0.6), Routing(), budget=0.5, allow_paid=True, now=NOW
    )
    assert budget.state == "blocked" and "budget 50%" in budget.reason
    # a lower block_at (once settable by a repository) must not lift the budget either
    low = Routing(block_at=0.3)
    lifted = assess("codex", "p", snap("codex", 0.6), low, budget=0.5, allow_paid=True, now=NOW)
    assert lifted.state == "blocked" and "budget 50%" in lifted.reason
    reserve = assess(
        "codex", "p", snap("codex", 0.7), Routing(), reserve=0.4, allow_paid=True, now=NOW
    )
    assert reserve.state == "blocked" and "kept for you" in reserve.reason


def test_codex_has_its_own_reserve() -> None:
    settings = Settings()
    assert settings.routing.codex_reserve == 0.40
    view = service.assess_pool(settings, snap("codex", 0.65), now=NOW)
    assert view.state == "blocked" and "40% kept for you" in view.reason
    other = service.assess_pool(settings, snap("antigravity", 0.65), now=NOW)
    assert other.state != "blocked"


def test_assess_pool_reads_allow_paid_per_provider() -> None:
    settings = Settings.model_validate({"providers": {"antigravity": {"allow_paid": True}}})
    allowed = service.assess_pool(settings, snap("antigravity", 0.1), paid=PAID, now=NOW)
    assert allowed.state != "blocked"
    other = service.assess_pool(settings, snap("codex", 0.1), paid=PAID, now=NOW)
    assert other.state == "blocked"


def test_paid_usage_and_reserves_are_user_file_only(tmp_path: Path) -> None:
    assert not ProviderSettings().allow_paid and ProviderSettings().max_ai_credits is None
    project = tmp_path / "repo"
    project.mkdir()
    for text in (
        "[providers.antigravity]\nallow_paid = true\n",
        "[providers.copilot]\nmax_ai_credits = 5\n",
        "[routing]\ncodex_reserve = 0\n",
        "[routing]\nclaude_reserve = 0\n",
        "[routing]\nblock_at = 1.0\n",
    ):
        (project / ".orchestra.toml").write_text(text, encoding="utf-8")
        with pytest.raises(ConfigError, match="only be set in the user config"):
            config.load_config(cwd=project, config_dir=tmp_path / "cfg")


def test_quota_collection_asks_for_paid_signals_only_while_paid_is_off(tmp_path: Path) -> None:
    calls: list[str] = []

    class Fake:
        name, human, direct_quota = "antigravity", False, True

        def __init__(self, allow: bool) -> None:
            self.settings = ProviderSettings(allow_paid=allow)

        async def quota(self) -> list[QuotaSnapshot]:
            calls.append("quota")
            return [snap("antigravity", 0.1)]

        async def quota_report(self) -> tuple[list[QuotaSnapshot], list[str]]:
            calls.append("report")
            return [snap("antigravity", 0.1)], list(PAID)

    with StateStore(tmp_path / "s.sqlite3") as store:
        off = asyncio.run(service.collect_quota({"antigravity": Fake(False)}, store))  # type: ignore[dict-item]
        on = asyncio.run(service.collect_quota({"antigravity": Fake(True)}, store))  # type: ignore[dict-item]
    assert calls == ["report", "quota"]
    assert off[0].paid == PAID and on[0].paid == ()


def test_copilot_gets_the_users_credit_ceiling(tmp_path: Path) -> None:
    def argv(**settings: object) -> list[str]:
        provider = Copilot(ProviderSettings(executable=(sys.executable,), **settings))  # type: ignore[arg-type]
        return provider.build_run(TaskRequest("x", tmp_path), tmp_path)[0]

    assert "--max-ai-credits" not in argv()
    found = argv(max_ai_credits=2.5)
    assert found[found.index("--max-ai-credits") + 1] == "2.5"


def test_status_shows_a_pool_blocked_by_paid_credits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from orchestra.cli import main
    from tests.unit.test_providers_fake import FAKE

    config_file = tmp_path / "config" / "config.toml"
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(
        f"[providers.antigravity]\nexecutable = ['{sys.executable}', '{FAKE}', 'agy', 'credits']\n"
        + "".join(f"[providers.{name}]\nenabled = false\n"
                  for name in ("claude_code", "codex", "copilot", "opencode")),
        encoding="utf-8",
    )  # fmt: skip
    assert main(["status", "--json"]) == 0
    rows = [row for row in json.loads(capsys.readouterr().out) if row["provider"] == "antigravity"]
    assert rows and all(row["state"] == "blocked" for row in rows)
    assert "paid usage is off" in rows[0]["reason"]
