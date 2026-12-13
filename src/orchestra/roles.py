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

ALIASES: dict[str, ProviderName] = {
    "claude-code": "claude-code",
    "claude": "claude-code",
    "codex": "codex",
    "openai": "codex",
    "antigravity": "antigravity",
    "agy": "antigravity",
    "gemini": "antigravity",
}

#: Vendor behind each provider — the critic must come from a different one than the author.
VENDOR: dict[ProviderName, str] = {
    "claude-code": "anthropic",
    "codex": "openai",
    "antigravity": "google",
    "manual": "human",
}

#: Reasonable defaults per provider for answering and reviewing (phase 4 makes this live).
DEFAULT_MODEL: dict[ProviderName, tuple[str, str | None]] = {
    "codex": ("gpt-6.2-sol", "medium"),
    "antigravity": ("gemini-4-neon-medium", None),
    "claude-code": ("sonnet", "medium"),
}


@dataclass(frozen=True, slots=True)
class RoleSpec:
    provider: ProviderName
    model: str | None = None
    effort: str | None = None

    @property
    def vendor(self) -> str:
        return VENDOR[self.provider]

    def with_defaults(self) -> RoleSpec:
        model, effort = DEFAULT_MODEL.get(self.provider, (None, None))
        return RoleSpec(self.provider, self.model or model, self.effort or effort)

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
    provider = ALIASES.get(name.strip().lower())
    if provider is None:
        raise OrchestraError(f"unknown provider in role {spec!r}; use one of {sorted(ALIASES)}")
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
    """Hard rule: a model never reviews work from its own vendor."""
    if author_vendor is not None and critic.vendor == author_vendor:
        raise OrchestraError(
            f"critic {critic} is from the same vendor ({critic.vendor}) as the author; "
            "a reviewer must come from a different vendor"
        )
