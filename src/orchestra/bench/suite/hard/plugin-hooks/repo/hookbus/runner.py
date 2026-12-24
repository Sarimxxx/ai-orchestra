"""Hook bus dispatch runner."""

from __future__ import annotations

from typing import Any

from hookbus.dispatch import HookResult
from hookbus.registry import HookRegistry
from hookbus.spec import PluginSpec


class HookBus:
    def __init__(self, registry: HookRegistry | None = None) -> None:
        self.registry = registry if registry is not None else HookRegistry()

    def register(self, spec: PluginSpec) -> None:
        self.registry.register(spec)

    def unregister(self, hook: str, name: str) -> bool:
        return self.registry.unregister(hook, name)

    def emit(self, hook: str, *args: Any, **kwargs: Any) -> list[HookResult]:
        plan = self.registry.snapshot(hook)
        results: list[HookResult] = []
        for entry in plan:
            value = entry.spec.fn(*args, **kwargs)
            results.append(HookResult(name=entry.spec.name, ok=True, value=value))
            if entry.spec.once:
                self.registry.unregister(hook, entry.spec.name)
        return results

    def waterfall(
        self, hook: str, value: Any, *args: Any, **kwargs: Any
    ) -> tuple[Any, list[HookResult]]:
        plan = self.registry.snapshot(hook)
        results: list[HookResult] = []
        current = value
        for entry in plan:
            current = entry.spec.fn(current, *args, **kwargs)
            results.append(HookResult(name=entry.spec.name, ok=True, value=current))
            if entry.spec.once:
                self.registry.unregister(hook, entry.spec.name)
        return current, results
