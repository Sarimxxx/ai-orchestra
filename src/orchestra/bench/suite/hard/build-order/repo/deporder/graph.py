"""A dependency graph: node -> the nodes it depends on."""

from __future__ import annotations

from collections.abc import Iterable, Iterator


class Graph:
    def __init__(self) -> None:
        # Dicts keep insertion order and double as ordered sets.
        self._deps: dict[str, dict[str, None]] = {}
        self._dependents: dict[str, dict[str, None]] = {}

    def _ensure(self, node: str) -> None:
        self._deps.setdefault(node, {})
        self._dependents.setdefault(node, {})

    def add(self, target: str, deps: Iterable[str] = ()) -> None:
        """Declare ``target`` (again) and add ``deps`` to what it depends on."""
        self._ensure(target)
        for dep in deps:
            self._ensure(dep)
            self._deps[target][dep] = None
            self._dependents[dep][target] = None

    @property
    def nodes(self) -> list[str]:
        """Every node, declared targets and leaves, in the order first seen."""
        return list(self._deps)

    def deps(self, node: str) -> list[str]:
        return list(self._deps[node])

    def dependents(self, node: str) -> list[str]:
        return list(self._dependents[node])

    def __contains__(self, node: object) -> bool:
        return node in self._deps

    def __iter__(self) -> Iterator[str]:
        return iter(self._deps)

    def __len__(self) -> int:
        return len(self._deps)

    def edges(self) -> list[tuple[str, str]]:
        return [(node, dep) for node, deps in self._deps.items() for dep in deps]
