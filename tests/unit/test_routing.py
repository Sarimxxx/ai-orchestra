"""Routing: weights, pool states, cost model, router, profiles and the new commands."""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from orchestra import autoroute, service
from orchestra.cli import main
from orchestra.core import config
from orchestra.core.config import ClaudeCodeSettings, ProviderSettings, Routing, Settings
from orchestra.core.errors import ConfigError, OrchestraError
from orchestra.core.models import QuotaSnapshot, QuotaWindow
from orchestra.core.state import StateStore
from orchestra.providers import Antigravity, ClaudeCode, Codex, Provider
from orchestra.providers.registry import PROVIDER_TYPES, section_name
from orchestra.roles import RoleSpec, ensure_independent_critic, parse_role, parse_roles
from orchestra.routing.costmodel import MIN_SAMPLES, CostEstimate, CostModel, window_delta
from orchestra.routing.pools import PoolView, assess
from orchestra.routing.router import Router, pool_of
from orchestra.routing.weights import CLAUDE_HEADLESS_FACTOR, model_weight

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
FAKE = Path(__file__).resolve().parent.parent / "helpers" / "fake_cli.py"
BINARY = {ClaudeCode: "claude", Codex: "codex", Antigravity: "agy"}


def snap(
    used_5h: float | None,
    used_week: float | None,
    *,
    week_reset_h: float = 100,
    provider: Any = "codex",
    pool: str = "codex",
) -> QuotaSnapshot:
    return QuotaSnapshot(
        provider=provider,
        pool=pool,
        windows=(
            QuotaWindow(kind="5h", used_fraction=used_5h, resets_at=NOW + timedelta(hours=3)),
            QuotaWindow(
                kind="weekly",
                used_fraction=used_week,
                resets_at=NOW + timedelta(hours=week_reset_h),
            ),
        ),
        observed_at=NOW,
        source="test",
    )


# ----------------------------------------------------------------------- weights
@pytest.mark.parametrize(
    ("model", "effort", "expected"),
    [
        ("gpt-6-luna", "high", 0.05 * 1.6),
        ("gpt-6.2-sol", None, 1.0),
        ("gpt-6.3-astra", "low", 1.3 * 0.6),
        ("gemini-4-neon-high", None, 1.0 * 1.6),
        ("gemini-4-hydrogen-low", None, 0.3 * 0.6),
        ("gemini-helium-xhigh", None, 0.3 * 2.5),
        ("claude-opus-5-5-medium", None, 1.0),
        ("haiku", "low", 0.05 * 0.6),
        ("mystery-model", None, 1.0),
        (None, None, 1.0),
    ],
)
def test_model_weight(model: str | None, effort: str | None, expected: float) -> None:
    assert model_weight(model, effort) == pytest.approx(expected)


def test_weight_overrides_and_longest_prefix() -> None:
    assert model_weight("gpt-6.3-astra", None, {"gpt-6.3-astra": 0.9}) == pytest.approx(0.9)
    assert model_weight("gpt-6-astra", None) == pytest.approx(4.0)  # not gpt-6.3-astra


# ------------------------------------------------------------------------- pools
@pytest.mark.parametrize(
    ("snapshot", "reserve", "state"),
    [
        (None, 0.0, "unknown"),
        (snap(None, None), 0.0, "unknown"),
        (snap(0.96, 0.1), 0.0, "blocked"),
        (snap(0.1, 0.97), 0.0, "blocked"),
        (snap(0.65, 0.2), 0.40, "blocked"),  # Claude reserve reached
        (snap(0.1, 0.3, week_reset_h=10), 0.0, "burn"),
        (snap(0.1, 0.9, week_reset_h=10), 0.0, "save"),  # resets soon but nearly spent
        (snap(0.1, 0.8, week_reset_h=150), 0.0, "save"),  # spending faster than time
        (snap(0.8, 0.1, week_reset_h=20 * 7), 0.0, "save"),
        (snap(0.1, 0.1), 0.0, "normal"),
    ],
)
def test_pool_states(snapshot: QuotaSnapshot | None, reserve: float, state: str) -> None:
    view = assess("codex", "codex", snapshot, Routing(), reserve=reserve, now=NOW)
    assert view.state == state, view.reason


def test_stale_window_that_already_reset_counts_as_empty() -> None:
    """Live bug: a 3-hour-old Claude snapshot kept the pool blocked after its 5h reset."""
    old = snap(0.96, 0.2)
    later = NOW + timedelta(hours=4)  # the 5h window (reset at NOW+3h) has rolled over
    assert assess("claude-code", "claude", old, Routing(), now=NOW).state == "blocked"
    assert assess("claude-code", "claude", old, Routing(), now=later).state == "normal"


@pytest.mark.parametrize(
    ("budget", "state", "reason"),
    [
        (None, "normal", "plenty left"),
        (0.3, "blocked", "5-hour window 35% used; budget 30%"),
        (0.99, "normal", "plenty left"),  # above block_at: block_at still rules
    ],
)
def test_budget_blocks_a_pool_early(budget: float | None, state: str, reason: str) -> None:
    view = assess("codex", "codex", snap(0.35, 0.1), Routing(), budget=budget, now=NOW)
    assert (view.state, view.reason) == (state, reason)


def test_budget_and_claude_reserve_the_stricter_wins() -> None:
    settings = Settings.model_validate({"providers": {"claude_code": {"budget": 0.5}}})
    snapshot = snap(0.55, 0.1, provider="claude-code", pool="claude")
    blocked = service.assess_pool(
        settings, snapshot, now=NOW
    )  # reserve 0.40 → limit 0.60; budget 0.5
    assert blocked.state == "blocked" and "budget 50%" in blocked.reason
    assert service.assess_pool(Settings(), snapshot, now=NOW).state == "normal"  # 55% < 60%


def test_a_full_window_of_another_length_blocks_the_pool() -> None:
    """A free plan may report, say, a daily window: it must block like the known ones."""
    daily = QuotaSnapshot(
        provider="codex",
        pool="codex",
        source="t",
        observed_at=NOW,
        windows=(QuotaWindow(kind="other", used_fraction=1.0, resets_at=NOW + timedelta(hours=9)),),
    )
    view = assess("codex", "codex", daily, Routing(), now=NOW)
    assert view.state == "blocked"
    assert view.resets_at == NOW + timedelta(hours=9)
    later = assess("codex", "codex", daily, Routing(), now=NOW + timedelta(hours=10))
    assert later.state == "unknown"  # rolled over; no 5h/weekly data to judge by


# -------------------------------------------------------------------- cost model
def test_window_delta() -> None:
    assert window_delta(snap(0.10, 0.1), snap(0.13, 0.1)) == pytest.approx(0.03)
    assert window_delta(snap(0.10, 0.1), snap(0.05, 0.1)) is None  # went down: new window
    # live (agy, 2026-12-13): sliding 5h window read 4.936% -> 4.928% after a tiny task
    assert window_delta(snap(0.049363, 0.1), snap(0.049283, 0.1)) == 0.0
    assert window_delta(snap(None, 0.1), snap(0.1, 0.1)) is None
    rolled = QuotaSnapshot(
        provider="codex",
        pool="codex",
        source="t",
        observed_at=NOW,
        windows=(QuotaWindow(kind="5h", used_fraction=0.2, resets_at=NOW + timedelta(hours=8)),),
    )
    assert window_delta(snap(0.1, 0.1), rolled) is None


def test_cost_model_needs_samples_then_averages(tmp_path: Path) -> None:
    with StateStore(tmp_path / "s.sqlite3") as store:
        model = CostModel(store)
        for used in (0.10, 0.12, 0.14):
            model.record("codex", "gpt-6.2-sol", "medium", snap(used, 0.1), snap(used + 0.02, 0.1))
            assert model.estimate("codex", "gpt-6.2-sol", "medium") is None or used == 0.14
        estimate = model.estimate("codex", "gpt-6.2-sol", "medium")
        assert estimate is not None
        assert estimate.samples == MIN_SAMPLES
        assert estimate.mean_fraction == pytest.approx(0.02)
        assert model.estimate("codex", "gpt-6-luna", "low") is None


# ------------------------------------------------------------------------ router
def router(
    pools: dict[tuple[Any, str], PoolView] | None = None,
    *,
    settings: Settings | None = None,
    strategy: Any = None,
    cost: Any = None,
    available: tuple[Any, ...] = ("codex", "antigravity", "claude-code"),
) -> Router:
    return Router(
        settings or Settings(), pools or {}, available=available, cost=cost, strategy=strategy
    )


def view(provider: Any, pool: str, state: Any) -> PoolView:
    return PoolView(provider, pool, state, f"{state} for test")


def test_default_ranking_follows_tier_preference() -> None:
    decision = router().decide("worker")
    assert decision.tier == "standard"
    assert [str(r.role) for r in decision.ranked] == [
        "codex:gpt-6.2-sol@medium",
        "antigravity:gemini-4-neon-medium",
        "claude-code:sonnet@medium",
    ]


def test_burn_pool_jumps_ahead_and_blocked_pool_is_excluded() -> None:
    pools = {
        ("antigravity", "Gemini Models"): view("antigravity", "Gemini Models", "burn"),
        ("codex", "codex"): view("codex", "codex", "blocked"),
    }
    decision = router(pools).decide("worker")
    assert decision.chosen is not None
    assert decision.chosen.role.provider == "antigravity"
    assert any("blocked" in why for _, why in decision.excluded)


def test_save_pool_drops_behind() -> None:
    pools = {("codex", "codex"): view("codex", "codex", "save")}
    assert router(pools).decide("worker").chosen.role.provider == "antigravity"  # type: ignore[union-attr]


def test_strategies_change_the_pick() -> None:
    economy = router(strategy="economy").decide("worker", "deep")
    quality = router(strategy="quality").decide("worker", "deep")
    assert economy.chosen is not None and quality.chosen is not None
    assert economy.chosen.role.provider != "claude-code"  # opus is the priciest headless
    assert quality.ranked[0].score >= quality.ranked[-1].score


def test_learned_cost_overrides_priors() -> None:
    def cost(provider: Any, model: Any, effort: Any) -> CostEstimate | None:
        return CostEstimate(0.30, 5) if provider == "codex" else None

    decision = router(cost=cost).decide("worker")
    assert decision.chosen is not None
    assert decision.chosen.role.provider == "antigravity"
    codex = next(r for r in decision.ranked if r.role.provider == "codex")
    assert any("measured 30.0%" in reason for reason in codex.reasons)


def test_explicit_role_wins_and_exclusions_apply() -> None:
    settings = Settings.model_validate({"roles": {"critic": "agy:gemini-4-neon-high"}})
    decision = router(settings=settings).decide("critic")
    assert decision.explicit
    assert str(decision.chosen.role) == "antigravity:gemini-4-neon-high"  # type: ignore[union-attr]
    blocked = router(settings=settings).decide("critic", exclude_vendors={"google"})
    assert blocked.chosen is None
    assert "same vendor" in blocked.excluded[0][1]


def test_disabled_providers_are_excluded() -> None:
    decision = router(available=("codex",)).decide("worker")
    assert [r.role.provider for r in decision.ranked] == ["codex"]
    assert sum("not enabled" in why for _, why in decision.excluded) == 2


def test_free_racers_and_vendor_boundary() -> None:
    racers = parse_roles("copilot,opencode")
    for worker in racers:
        settings = Settings.model_validate({"roles": {"worker": str(worker)}})
        choice = router(settings=settings, available=(worker.provider,)).decide("worker")
        assert choice.explicit and choice.chosen and choice.chosen.role == worker.with_defaults()
    zen = racers[1].with_defaults()
    with pytest.raises(OrchestraError, match="same vendor"):
        ensure_independent_critic(RoleSpec("opencode", "openrouter/x/y:free"), zen.vendor)
    ensure_independent_critic(racers[0], zen.vendor)


def test_local_model_can_write_but_never_reviews() -> None:
    local = "opencode:ollama/qwen3:4b"
    settings = Settings.model_validate({"routing": {"tiers": {"standard": [local, "copilot"]}}})
    routes = router(settings=settings, available=("opencode", "copilot"))
    assert str(autoroute.pick_one(routes, "worker")) == local
    assert autoroute.pick_one(routes, "critic", exclude_vendors={"openai"}) == RoleSpec(
        "copilot", "auto"
    )


def test_routed_write_asks_for_capability_even_for_a_different_role(tmp_path: Path) -> None:
    from orchestra.providers import Copilot, OpenCode
    from tests.unit.test_providers_fake import make as fake

    specs = ["opencode:opencode/paid", "copilot"]
    settings = Settings.model_validate({"routing": {"tiers": {"standard": specs}}})
    providers = {"opencode": fake(OpenCode), "copilot": fake(Copilot, "probe-work")}
    with StateStore(tmp_path / "s.sqlite3") as store:
        result = asyncio.run(
            autoroute.run_routed(
                settings,
                providers,
                store,
                prompt="edit",
                cwd=tmp_path,
                role_name="reader",
                access="workspace-write",
            )
        )
    assert result.result.ok and result.result.provider == "copilot"
    assert (tmp_path / "app.py").is_file()


def test_claude_carries_the_headless_factor() -> None:
    ranked = {r.role.provider: r for r in router(strategy="economy").decide("scout").ranked}
    reasons = " ".join(ranked["claude-code"].reasons)
    # haiku@low prior 0.05 x 0.6 = 0.03; x1.8 for headless `claude -p` = 0.054
    assert f"cost weight {0.05 * 0.6 * CLAUDE_HEADLESS_FACTOR:.2f}" in reasons
    assert "cost weight 0.03" not in reasons


def test_free_first_puts_free_plans_ahead() -> None:
    plans: dict[Any, Any] = {"antigravity": "free", "codex": "paid"}
    balanced = Router(Settings(), {}, available=("codex", "antigravity"), plans=plans)
    first = balanced.decide("worker")
    assert first.chosen is not None and first.chosen.role.provider == "codex"
    assert "plan free" in next(r for r in first.ranked if r.role.provider == "antigravity").reasons
    free = Router(
        Settings(), {}, available=("codex", "antigravity"), plans=plans, strategy="free-first"
    ).decide("worker")
    assert free.chosen is not None and free.chosen.role.provider == "antigravity"
    assert "free-first: +4" in free.chosen.reasons
    codex = next(r for r in free.ranked if r.role.provider == "codex")
    assert not any(reason.startswith("free-first") for reason in codex.reasons)


def test_free_first_ranks_local_between_free_and_paid() -> None:
    plans: dict[Any, Any] = {"codex": "paid", "antigravity": "local", "claude-code": "free"}
    decision = router(strategy="free-first").decide("worker")  # no plans: tier order
    assert decision.chosen is not None and decision.chosen.role.provider == "codex"
    ranked = Router(Settings(), {}, available=tuple(plans), plans=plans, strategy="free-first")
    order = [r.role.provider for r in ranked.decide("worker").ranked]
    assert order == ["claude-code", "antigravity", "codex"]


def test_free_first_does_not_lift_a_blocked_free_pool() -> None:
    pools = {("antigravity", "Gemini Models"): view("antigravity", "Gemini Models", "blocked")}
    plans: dict[Any, Any] = {"antigravity": "free"}
    decision = Router(
        Settings(), pools, available=("codex", "antigravity"), plans=plans, strategy="free-first"
    ).decide("worker")
    assert [r.role.provider for r in decision.ranked] == ["codex"]


def test_no_agent_error_names_the_reset_and_parks() -> None:
    resets = NOW + timedelta(hours=5)
    pools = {
        ("codex", "codex"): PoolView("codex", "codex", "blocked", "weekly window 100% used",
                                     resets_at=resets),
    }  # fmt: skip
    decision = router(pools, available=("codex",)).decide("worker")
    assert decision.chosen is None
    message = autoroute.explain_empty(decision)
    assert f"resets {resets.astimezone():%Y-%m-%d %H:%M}" in message
    assert "try again after the reset (paid overflow is never used)" in message
    unavailable = router(available=()).decide("worker")
    assert "after the reset" not in autoroute.explain_empty(unavailable)
    assert autoroute.no_agent(decision).parked
    assert not autoroute.no_agent(unavailable).parked


def test_pool_of() -> None:
    assert pool_of(RoleSpec("antigravity", "claude-opus-5-5-high")) == "Claude and GPT models"
    assert pool_of(RoleSpec("antigravity", "gemini-4-neon-high")) == "Gemini Models"
    assert pool_of(RoleSpec("claude-code", "opus")) == "claude"


# ---------------------------------------------------------------- config/profiles
def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_profiles_layer_between_user_and_project(tmp_path: Path) -> None:
    user_dir, repo = tmp_path / "cfg", tmp_path / "repo"
    write(
        user_dir / "config.toml",
        'profile = "mine"\n[routing]\nclaude_reserve = 0.5\n'
        '[profiles.mine]\nrouting = { strategy = "economy" }\n',
    )
    write(repo / ".orchestra.toml", '[roles]\ncritic = "codex"\n')
    loaded = config.load_config(cwd=repo, config_dir=user_dir)
    assert loaded.profile == "mine"
    assert loaded.settings.routing.strategy == "economy"
    assert loaded.settings.routing.claude_reserve == 0.5
    assert loaded.settings.roles.critic == "codex"
    assert loaded.sources["routing.strategy"] == "profile:mine"
    assert loaded.sources["routing.claude_reserve"] == "user"
    assert loaded.sources["roles.critic"] == "project"
    assert loaded.sources["roles.worker"] == "default"
    flagged = config.load_config(
        cwd=repo,
        config_dir=user_dir,
        profile="night-burn",
        overrides={"routing": {"strategy": "quality"}},
    )
    assert flagged.settings.routing.strategy == "quality"
    assert flagged.settings.routing.claude_reserve == 0.10
    assert flagged.sources["routing.strategy"] == "flag"


def test_the_free_profile_has_a_critic_without_claude_and_codex(tmp_path: Path) -> None:
    settings = config.load_config(cwd=tmp_path, config_dir=tmp_path, profile="free").settings
    sections = {name: settings.providers.section(section_name(name)) for name in PROVIDER_TYPES}
    names = {name for name, section in sections.items() if section is None or section.enabled}
    assert {"antigravity", "copilot", "opencode"} <= names
    assert not {"codex", "claude-code"} & names
    tiers = settings.routing.tiers
    for tier in (tiers.quick, tiers.standard, tiers.deep):
        vendors = {parse_role(spec).vendor for spec in tier}
        assert len(vendors) == 3  # whoever writes, another vendor can review


def test_profile_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown profile"):
        config.load_config(cwd=tmp_path, config_dir=tmp_path, profile="nope")
    write(tmp_path / "repo" / ".orchestra.toml", "[profiles.x]\nroles = {}\n")
    with pytest.raises(ConfigError, match="profiles"):
        config.load_config(cwd=tmp_path / "repo", config_dir=tmp_path / "cfg")
    # a repository must not select one of the user's (trusted) profiles either
    write(tmp_path / "repo2" / ".orchestra.toml", 'profile = "mine"\n')
    with pytest.raises(ConfigError, match="profile may only be set in the user config"):
        config.load_config(cwd=tmp_path / "repo2", config_dir=tmp_path / "cfg")


@pytest.mark.parametrize("spec", ["codex:", "codex@", "co dex", "codex:x@y@z"])
def test_role_specs_are_validated(spec: str) -> None:
    with pytest.raises(ValueError, match="invalid role spec"):
        Settings.model_validate({"roles": {"worker": spec}})


# ---------------------------------------------------------------- live services
def make(kind: type[Provider], scenario: str = "ok") -> Provider:
    settings_type = ClaudeCodeSettings if kind is ClaudeCode else ProviderSettings
    return kind(
        settings_type(
            executable=(sys.executable, str(FAKE), BINARY[kind], scenario),
            timeout_s=60,
            idle_timeout_s=30,
        )
    )


def test_run_routed_fails_over_to_another_vendor(tmp_path: Path) -> None:
    settings = Settings.model_validate(
        {
            "routing": {
                "tiers": {"standard": ["codex:gpt-6.2-sol@medium", "claude-code:sonnet@medium"]}
            }
        }
    )
    providers = {"codex": make(Codex, "quota-on-turn"), "claude-code": make(ClaudeCode)}
    with StateStore(tmp_path / "s.sqlite3") as store:
        run = asyncio.run(
            autoroute.run_routed(
                settings, providers, store, prompt="hi", cwd=tmp_path, role_name="worker"
            )
        )
        assert [c.role.provider for c in run.attempts] == ["codex", "claude-code"]
        assert run.result.ok
        assert [a.outcome for a in store.attempts(1)] == ["quota", "success"]


def test_run_routed_records_cost_samples(tmp_path: Path) -> None:
    settings = Settings.model_validate(
        {"routing": {"tiers": {"standard": ["codex:gpt-6-luna@low"]}}}
    )
    with StateStore(tmp_path / "s.sqlite3") as store:
        run = asyncio.run(
            autoroute.run_routed(
                settings,
                {"codex": make(Codex)},
                store,
                prompt="hi",
                cwd=tmp_path,
                role_name="worker",
            )
        )
        assert run.result.ok
        assert run.cost_sample == 0.0  # the fake's quota does not move
        assert store.cost_samples("codex", "gpt-6-luna", "low") == [0.0]


def test_run_routed_with_nothing_available(tmp_path: Path) -> None:
    settings = Settings.model_validate({"roles": {"worker": "claude"}})
    with (
        StateStore(tmp_path / "s.sqlite3") as store,
        pytest.raises(OrchestraError, match="no agent"),
    ):
        asyncio.run(
            autoroute.run_routed(
                settings,
                {"codex": make(Codex)},
                store,
                prompt="hi",
                cwd=tmp_path,
                role_name="worker",
            )
        )


def test_pick_members_distinct_vendors(tmp_path: Path) -> None:
    providers = {kind.name: make(kind) for kind in (Codex, Antigravity, ClaudeCode)}
    with StateStore(tmp_path / "s.sqlite3") as store:
        r = asyncio.run(autoroute.make_router(Settings(), providers, store))
        members = autoroute.pick_members(r, 3)
        assert len({m.vendor for m in members}) == 3
        assert autoroute.pick_one(r, "critic", exclude_vendors={"openai"}).vendor != "openai"
    only = Router(Settings(), {}, available=("codex",))
    with pytest.raises(OrchestraError, match="fewer than two"):
        autoroute.pick_members(only, 2)


def test_provider_plans_detect_only_when_asked(tmp_path: Path) -> None:
    providers = {kind.name: make(kind, "free") for kind in (Codex, Antigravity, ClaudeCode)}
    configured = asyncio.run(autoroute.provider_plans(providers, detect=False))
    assert configured == {"codex": None, "antigravity": None, "claude-code": None}
    detected = asyncio.run(autoroute.provider_plans(providers, detect=True))
    assert detected == {"codex": "free", "antigravity": None, "claude-code": "free"}
    with StateStore(tmp_path / "s.sqlite3") as store:
        r = asyncio.run(autoroute.make_router(Settings(), providers, store, "free-first"))
    assert r.plans == detected


# --------------------------------------------------------------------------- CLI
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
        ]
    path = tmp_path / "config" / "config.toml"
    write(path, "\n".join(lines) + "\n")
    return path


@pytest.mark.usefixtures("fake_config")
def test_cli_route_models_config_profiles(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["route", "--role", "critic", "--author", "codex", "--json"]) == 0
    decision = json.loads(capsys.readouterr().out)
    assert all(not r["role"].startswith("codex") for r in decision["ranked"])
    assert main(["--strategy", "economy", "route", "--tier", "deep"]) == 0
    assert "strategy economy" in capsys.readouterr().out
    assert main(["models", "--json"]) == 0
    models = json.loads(capsys.readouterr().out)
    assert {m["provider"] for m in models} == {
        "claude-code", "codex", "antigravity", "copilot", "opencode"
    }  # fmt: skip
    assert main(["--profile", "cheap", "config", "--sources"]) == 0
    out = capsys.readouterr().out
    assert 'routing.strategy = "economy"   [profile:cheap]' in out
    assert main(["profiles"]) == 0
    assert "night-burn" in capsys.readouterr().out


@pytest.mark.usefixtures("fake_config")
def test_cli_ask_auto_and_status(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["ask", "--cwd", str(tmp_path), "--tier", "quick", "hello"]) == 0
    captured = capsys.readouterr()
    assert captured.err.splitlines()[-1].startswith("routed: ")  # after the live steps
    assert captured.err.startswith("checking quotas")  # no silent wait while routing
    assert json.loads(captured.out)["prompt"] == "hello"
    assert main(["ask", "--model", "x", "hi"]) == 2
    assert "explicit --provider" in capsys.readouterr().err
    assert main(["status"]) == 0
    assert "[" in capsys.readouterr().out
    assert main(["status", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert any(row["state"] for row in rows)


def test_cli_init(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["init"]) == 0
    target = tmp_path / "config" / "config.toml"
    assert target.is_file()
    assert main(["init"]) == 2
    assert "--force" in capsys.readouterr().err
    assert main(["init", "--force"]) == 0
    assert config.load_config().settings.routing.claude_reserve == 0.40
