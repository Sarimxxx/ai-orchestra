"""Plugin specification dataclass and introspection helpers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PluginSpec:
    """Declarative specification for a plugin registered on a named hook."""

    name: str
    hook: str
    fn: Callable[..., Any]
    priority: int = 0
    before: tuple[str, ...] = ()
    after: tuple[str, ...] = ()
    once: bool = False

    def has_constraints(self) -> bool:
        """Return ``True`` when the plugin declares ``before`` or ``after`` edges."""
        return bool(self.before or self.after)

    def referenced_plugins(self) -> frozenset[str]:
        """Return the set of plugin names referenced in ``before`` or ``after``."""
        return frozenset(self.before) | frozenset(self.after)

    def describe(self) -> str:
        """Return a readable summary string for diagnostics and logs."""
        flags = " [once]" if self.once else ""
        return f"{self.hook}:{self.name} (priority={self.priority}){flags}"

    def is_ordered_relative_to(self, other_name: str) -> bool:
        """Return ``True`` when this plugin explicitly references ``other_name``."""
        return other_name in self.before or other_name in self.after


def group_by_hook(specs: list[PluginSpec]) -> dict[str, list[PluginSpec]]:
    """Group a list of plugin specifications by hook name, preserving order."""
    grouped: dict[str, list[PluginSpec]] = {}
    for spec in specs:
        grouped.setdefault(spec.hook, []).append(spec)
    return grouped


def find_spec(specs: list[PluginSpec], hook: str, name: str) -> PluginSpec | None:
    """Locate a plugin specification by ``(hook, name)``, or ``None`` if missing."""
    for spec in specs:
        if spec.hook == hook and spec.name == name:
            return spec
    return None


def dependency_pairs(specs: list[PluginSpec]) -> list[tuple[str, str]]:
    """Return directed ``(earlier, later)`` constraint pairs declared by ``specs``."""
    pairs: list[tuple[str, str]] = []
    for spec in specs:
        for target in spec.before:
            pairs.append((spec.name, target))
        for source in spec.after:
            pairs.append((source, spec.name))
    return pairs


def filter_once_specs(specs: list[PluginSpec]) -> list[PluginSpec]:
    """Return only specifications marked ``once=True``."""
    return [spec for spec in specs if spec.once]


def validate_unique_names(specs: list[PluginSpec]) -> list[str]:
    """Return human-readable duplicate ``(hook, name)`` warnings if any exist."""
    seen: set[tuple[str, str]] = set()
    warnings: list[str] = []
    for spec in specs:
        key = (spec.hook, spec.name)
        if key in seen:
            warnings.append(f"duplicate plugin {spec.name!r} on hook {spec.hook!r}")
        else:
            seen.add(key)
    return warnings
