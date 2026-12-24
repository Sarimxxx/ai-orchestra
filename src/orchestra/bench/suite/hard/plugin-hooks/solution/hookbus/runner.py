"""Hook bus dispatch runner."""

from __future__ import annotations

from typing import Any

from hookbus.dispatch import HookResult, invoke_isolated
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
            if not self.registry.is_active(entry):
                continue
            if entry.spec.once:
                self.registry.unregister(hook, entry.spec.name)
            ok, value, error = invoke_isolated(entry.spec.fn, *args, **kwargs)
            results.append(HookResult(name=entry.spec.name, ok=ok, value=value, error=error))
        return results

    def waterfall(
        self, hook: str, value: Any, *args: Any, **kwargs: Any
    ) -> tuple[Any, list[HookResult]]:
        plan = self.registry.snapshot(hook)
        results: list[HookResult] = []
        current = value
        for entry in plan:
            if not self.registry.is_active(entry):
                continue
            if entry.spec.once:
                self.registry.unregister(hook, entry.spec.name)
            ok, out, error = invoke_isolated(entry.spec.fn, current, *args, **kwargs)
            if ok:
                current = out
            results.append(HookResult(name=entry.spec.name, ok=ok, value=out, error=error))
        return current, results
