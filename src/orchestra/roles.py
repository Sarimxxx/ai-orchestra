"""Role specs: ``provider[:model][@effort]`` — any agent can play any role.

Examples: ``codex``, ``codex:gpt-6.3-astra@medium``, ``agy:gemini-4-neon-high``,
``claude:sonnet@low``. Provider aliases: ``claude`` → ``claude-code``,
``agy``/``gemini`` → ``antigravity``.
"""

from __future__ import annotations

from dataclasses import dataclass

from orchestra.core.errors import OrchestraError
from orchestra.core.models import ProviderName
from orchestra.providers.base import ProviderError, safe_token
from orchestra.providers.registry import alias_names, provider_type, resolve_alias


@dataclass(frozen=True, slots=True)
class RoleSpec:
    provider: ProviderName
    model: str | None = None
    effort: str | None = None

    @property
    def vendor(self) -> str:
        """Company behind the provider: a critic must come from a different one."""
        return provider_type(self.provider).vendor

    def with_defaults(self) -> RoleSpec:
        kind = provider_type(self.provider)
        return RoleSpec(
            self.provider, self.model or kind.default_model, self.effort or kind.default_effort
        )

    def __str__(self) -> str:
        text: str = self.provider
        if self.model:
            text += f":{self.model}"
        if self.effort:
            text += f"@{self.effort}"
        return text


def parse_role(spec: str) -> RoleSpec:
    text = spec.strip()
    rest, _, effort = text.partition("@")
    name, _, model = rest.partition(":")
    provider = resolve_alias(name)
    if provider is None:
        raise OrchestraError(f"unknown provider in role {spec!r}; use one of {alias_names()}")
    try:
        return RoleSpec(
            provider,
            safe_token(model, "model") if model else None,
            safe_token(effort, "effort") if effort else None,
        )
    except ProviderError as exc:
        raise OrchestraError(f"invalid role {spec!r}: {exc}") from exc


def parse_roles(specs: str) -> list[RoleSpec]:
    """Comma-separated role list."""
    return [parse_role(part) for part in specs.split(",") if part.strip()]


def ensure_independent_critic(critic: RoleSpec, author_vendor: str | None) -> None:
    """Hard rules: a model never reviews work from its own vendor, and a local model never
    reviews at all until a read-only canary covers local models (plan step B.5)."""
    if critic.model and critic.model.lower().startswith("ollama/"):
        raise OrchestraError(
            f"critic {critic} is a local model; local models cannot review yet "
            "(no read-only canary covers them)"
        )
    if author_vendor is not None and critic.vendor == author_vendor:
        raise OrchestraError(
            f"critic {critic} is from the same vendor ({critic.vendor}) as the author; "
            "a reviewer must come from a different vendor"
        )
