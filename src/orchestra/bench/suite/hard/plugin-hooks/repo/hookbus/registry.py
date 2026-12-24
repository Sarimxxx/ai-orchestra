"""Plugin registry and ordering helpers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from hookbus.errors import HookError
from hookbus.spec import PluginSpec


@dataclass(frozen=True)
class RegisteredPlugin:
    spec: PluginSpec
    seq: int


def sort_by_priority(plugins: Sequence[PluginSpec]) -> list[PluginSpec]:
    """Sort plugins solely by numeric priority for UI/debug listings.

    WARNING: Ignores ``before``/``after`` dependency constraints and registration
    sequence tie-breaking. Do NOT use for hook dispatch ordering (README.md).
    """
    return sorted(plugins, key=lambda p: p.priority)


class HookRegistry:
    def __init__(self) -> None:
        self._hooks: dict[str, dict[str, RegisteredPlugin]] = {}
        self._next_seq = 0

    def register(self, spec: PluginSpec) -> RegisteredPlugin:
        bucket = self._hooks.setdefault(spec.hook, {})
        if spec.name in bucket:
            raise HookError(f"plugin {spec.name!r} already registered for hook {spec.hook!r}")
        self._next_seq += 1
        entry = RegisteredPlugin(spec=spec, seq=self._next_seq)
        bucket[spec.name] = entry
        return entry

    def unregister(self, hook: str, name: str) -> bool:
        bucket = self._hooks.get(hook)
        if bucket is None or name not in bucket:
            return False
        del bucket[name]
        return True

    def is_active(self, entry: RegisteredPlugin) -> bool:
        bucket = self._hooks.get(entry.spec.hook)
        return bucket is not None and bucket.get(entry.spec.name) is entry

    def snapshot(self, hook: str) -> list[RegisteredPlugin]:
        bucket = self._hooks.get(hook, {})
        ordered = sort_by_priority([item.spec for item in bucket.values()])
        return [bucket[spec.name] for spec in ordered]

    def resolve(self, hook: str) -> list[PluginSpec]:
        return [entry.spec for entry in self.snapshot(hook)]
