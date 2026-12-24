"""The set of agent CLIs ai-orchestra can drive.

Adding one is a module in this package (a :class:`Provider` subclass) plus one line in
``_BUILTIN``; every table that used to list providers by hand (aliases, vendors, default
models, overage hints, quota pools, config sections) now reads the class attributes.
"""

from __future__ import annotations

import re

from orchestra.core.errors import OrchestraError
from orchestra.providers.antigravity import Antigravity
from orchestra.providers.base import Provider
from orchestra.providers.claude_code import ClaudeCode
from orchestra.providers.codex import Codex
from orchestra.providers.copilot import Copilot
from orchestra.providers.manual import ManualRelay
from orchestra.providers.opencode import OpenCode

#: Provider names double as config section names (``-`` becomes ``_``) and argv tokens.
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,31}$")

PROVIDER_TYPES: dict[str, type[Provider]] = {}
_ALIASES: dict[str, str] = {}


def register_provider(provider_type: type[Provider]) -> type[Provider]:
    """Add a provider; its name and aliases must be new and well-formed."""
    name = provider_type.name
    if not NAME_PATTERN.fullmatch(name):
        raise OrchestraError(f"invalid provider name {name!r}")
    if not getattr(provider_type, "vendor", ""):
        raise OrchestraError(f"provider {name!r} must declare its vendor")
    existing = PROVIDER_TYPES.get(name)
    if existing is provider_type:
        return provider_type
    for alias in (name, *provider_type.aliases):
        owner = _ALIASES.get(alias)
        if owner is not None or alias in PROVIDER_TYPES:
            raise OrchestraError(f"provider name or alias {alias!r} is already taken")
    PROVIDER_TYPES[name] = provider_type
    for alias in (name, *provider_type.aliases):
        _ALIASES[alias] = name
    return provider_type


def provider_type(name: str) -> type[Provider]:
    try:
        return PROVIDER_TYPES[name]
    except KeyError:
        raise OrchestraError(
            f"unknown provider {name!r}; known: {', '.join(sorted(PROVIDER_TYPES))}"
        ) from None


def resolve_alias(name: str) -> str | None:
    """The provider a name or alias refers to (case-insensitive), or ``None``."""
    return _ALIASES.get(name.strip().lower())


def alias_names() -> list[str]:
    return sorted(_ALIASES)


def section_name(name: str) -> str:
    """``claude-code`` is configured in ``[providers.claude_code]``."""
    return name.replace("-", "_")


_BUILTIN: tuple[type[Provider], ...] = (
    ClaudeCode,
    Codex,
    Antigravity,
    Copilot,
    OpenCode,
    ManualRelay,
)
for _type in _BUILTIN:
    register_provider(_type)
