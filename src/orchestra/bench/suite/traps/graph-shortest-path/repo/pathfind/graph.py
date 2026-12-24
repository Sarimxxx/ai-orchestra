"""Directed weighted graph representation (README.md, "Graph")."""

from __future__ import annotations

from collections import deque


class Graph:
    def __init__(self) -> None:
        self._adj: dict[str, list[tuple[str, float]]] = {}

    def add_node(self, node: str) -> None:
        self._adj.setdefault(node, [])

    def add_edge(self, src: str, dst: str, weight: float) -> None:
        self._adj.setdefault(src, []).append((dst, float(weight)))
        self._adj.setdefault(dst, [])

    def nodes(self) -> list[str]:
        return sorted(self._adj)

    def neighbors(self, node: str) -> list[tuple[str, float]]:
        return list(self._adj.get(node, ()))

    def reachable(self, source: str) -> set[str]:
        if source not in self._adj:
            return set()
        seen = {source}
        queue = deque([source])
        while queue:
            current = queue.popleft()
            for nxt, _weight in self._adj[current]:
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        return seen
