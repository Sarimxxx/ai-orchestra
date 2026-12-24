"""Plugin registry and ordering helpers."""

from __future__ import annotations

import heapq
from collections.abc import Sequence
from dataclasses import dataclass

from hookbus.errors import CycleError, HookError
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
        if not bucket:
            return []
        adj: dict[str, set[str]] = {name: set() for name in bucket}
        indegree: dict[str, int] = dict.fromkeys(bucket, 0)

        def add_edge(src: str, dst: str) -> None:
            if src == dst:
                raise CycleError(f"self-dependency on plugin {src!r} for hook {hook!r}")
            if dst not in adj[src]:
                adj[src].add(dst)
                indegree[dst] += 1

        for name, entry in bucket.items():
            for target in entry.spec.before:
                if target in bucket:
                    add_edge(name, target)
            for source in entry.spec.after:
                if source in bucket:
                    add_edge(source, name)

        heap: list[tuple[int, int, str]] = [
            (entry.spec.priority, entry.seq, name)
            for name, entry in bucket.items()
            if indegree[name] == 0
        ]
        heapq.heapify(heap)
        ordered: list[RegisteredPlugin] = []
        while heap:
            _prio, _seq, name = heapq.heappop(heap)
            ordered.append(bucket[name])
            for nxt in adj[name]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    nxt_entry = bucket[nxt]
                    heapq.heappush(heap, (nxt_entry.spec.priority, nxt_entry.seq, nxt))

        if len(ordered) != len(bucket):
            raise CycleError(f"dependency cycle in hook {hook!r}")
        return ordered

    def resolve(self, hook: str) -> list[PluginSpec]:
        return [entry.spec for entry in self.snapshot(hook)]
