"""The provider registry: a new agent CLI is one class plus one registration."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import ClassVar

import pytest
from pydantic import ValidationError

from orchestra import service
from orchestra.core.config import Settings
from orchestra.core.errors import OrchestraError
from orchestra.core.models import QuotaSnapshot
from orchestra.core.process import ProcessResult
from orchestra.providers.base import AuthStatus, ModelInfo, Provider, TaskRequest, TaskResult
from orchestra.providers.registry import (
    _ALIASES,
    PROVIDER_TYPES,
    provider_type,
    register_provider,
    resolve_alias,
    section_name,
)
from orchestra.roles import parse_role, parse_roles
from orchestra.routing.router import Router, pool_of


class _Toy(Provider):
    name: ClassVar = "toy-cli"
    binary: ClassVar = "toy"
    label: ClassVar = "Toy CLI"
    direct_quota: ClassVar = False
    probe_model: ClassVar = "toy-small"
    default_model: ClassVar = "toy-large"
    default_effort: ClassVar = "high"
    vendor: ClassVar = "toyco"
    aliases: ClassVar = ("toy",)
    overage_hint: ClassVar = "keep Toy credits off"

    async def auth_status(self) -> AuthStatus:
        return AuthStatus(signed_in=True, subscription=True, method="toy")

    async def catalog(self) -> list[ModelInfo]:
        return []

    async def quota(self) -> list[QuotaSnapshot]:
        return []

    def build_run(self, request: TaskRequest, scratch: Path) -> tuple[list[str], bytes]:
        return [], b""

    def parse_run(self, result: ProcessResult, request: TaskRequest) -> TaskResult:
        return TaskResult(provider=self.name, ok=True, text="", model=None)


@pytest.fixture
def toy() -> Iterator[type[Provider]]:
    register_provider(_Toy)
    try:
        yield _Toy
    finally:
        PROVIDER_TYPES.pop(_Toy.name, None)
        for alias in (_Toy.name, *_Toy.aliases):
            _ALIASES.pop(alias, None)


def test_builtin_providers_are_registered() -> None:
    assert set(PROVIDER_TYPES) == {
        "claude-code",
        "codex",
        "antigravity",
        "copilot",
        "opencode",
        "manual",
    }
    assert resolve_alias("Claude") == "claude-code"
    assert resolve_alias("agy") == resolve_alias("gemini") == "antigravity"
    assert resolve_alias("nope") is None
    assert provider_type("codex").vendor == "openai"
    with pytest.raises(OrchestraError, match="unknown provider 'nope'"):
        provider_type("nope")


def test_a_registered_provider_works_everywhere(toy: type[Provider]) -> None:
    role = parse_role("toy:toy-mini@low")
    assert role.provider == "toy-cli"
    assert role.vendor == "toyco"
    assert str(parse_role("toy").with_defaults()) == "toy-cli:toy-large@high"
    assert pool_of(role) == "toy-cli"

    built = service.build_providers(Settings())
    assert isinstance(built["toy-cli"], toy)
    off = Settings.model_validate({"providers": {"toy_cli": {"enabled": False}}})
    assert "toy-cli" not in service.build_providers(off)
    custom = Settings.model_validate({"providers": {"toy_cli": {"timeout_s": 5}}})
    assert service.build_providers(custom)["toy-cli"].settings.timeout_s == 5


def test_doctor_lists_overage_hints_from_the_classes(toy: type[Provider]) -> None:
    providers = service.build_providers(Settings(), only=["toy-cli", "codex"])
    hints = {name: provider.overage_hint for name, provider in providers.items()}
    assert hints["toy-cli"] == "keep Toy credits off"
    assert "Codex" in (hints["codex"] or "")


def test_writer_capability_is_opt_in(toy: type[Provider]) -> None:
    settings = Settings.model_validate({"routing": {"tiers": {"standard": ["toy", "copilot"]}}})
    router = Router(settings, {}, available=(toy.name, "copilot"))
    assert [r.role.provider for r in router.decide("worker").ranked] == ["copilot"]
    assert [r.role.provider for r in router.decide("planner", "standard").ranked] == [
        toy.name,
        "copilot",
    ]
    pinned = Settings.model_validate({"roles": {"worker": "toy"}})
    assert Router(pinned, {}, available=(toy.name,)).decide("worker").chosen is None


def test_names_and_aliases_must_be_unique_and_well_formed(toy: type[Provider]) -> None:
    assert register_provider(toy) is toy  # registering the same class twice is a no-op

    class Clash(_Toy):
        name: ClassVar = "other-cli"
        aliases: ClassVar = ("claude",)

    with pytest.raises(OrchestraError, match="'claude' is already taken"):
        register_provider(Clash)

    class BadName(_Toy):
        name: ClassVar = "Bad Name"
        aliases: ClassVar = ()

    with pytest.raises(OrchestraError, match="invalid provider name"):
        register_provider(BadName)
    assert "other-cli" not in PROVIDER_TYPES


def test_unknown_or_malformed_provider_sections_are_errors() -> None:
    typo = Settings.model_validate({"providers": {"codx": {"enabled": False}}})
    with pytest.raises(OrchestraError, match=r"\[providers\.codx\]"):
        service.build_providers(typo)
    with pytest.raises(ValidationError):
        Settings.model_validate({"providers": {"Bad-Name": {}}})
    with pytest.raises(ValidationError):
        Settings.model_validate({"providers": {"opencode": {"bogus": 1}}})


def test_manual_relay_can_be_named_as_a_council_member() -> None:
    """README documents ``--members codex,manual``; the old alias table rejected it."""
    assert [role.provider for role in parse_roles("codex,manual")] == ["codex", "manual"]
    assert parse_role("manual").vendor == "human"


@pytest.mark.parametrize("role", ["planner", "worker", "critic", "scout", "synthesizer"])
def test_config_cannot_pin_a_role_to_the_manual_relay(role: str) -> None:
    """Only the command line may name the relay; a project file must not park a run on it."""
    with pytest.raises(ValidationError, match="manual relay cannot be set in config"):
        Settings.model_validate({"roles": {role: "manual"}})
    with pytest.raises(ValidationError, match="manual relay cannot be set in config"):
        Settings.model_validate({"roles": {role: "manual:web-chat"}})


def test_provider_names_are_validated_in_records() -> None:
    with pytest.raises(ValidationError):
        QuotaSnapshot(provider="Not Valid", pool="p", windows=(), source="x")
    assert QuotaSnapshot(provider="retired-cli", pool="p", windows=(), source="x")


def test_section_name() -> None:
    assert section_name("claude-code") == "claude_code"
