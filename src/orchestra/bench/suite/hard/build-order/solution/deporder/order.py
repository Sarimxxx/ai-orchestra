"""Build order and parallel levels (README.md, "Ordering")."""

from __future__ import annotations

import heapq

from deporder.errors import CycleError
from deporder.graph import Graph


def _path_back(graph: Graph, start: str) -> list[str] | None:
    """Nodes from ``start`` along dependencies (alphabetical first) back to ``start``."""
    path = [start]
    seen = {start}

    def walk(node: str) -> bool:
        for dep in sorted(graph.deps(node)):
            if dep == start:
                return True
            if dep not in seen:
                seen.add(dep)
                path.append(dep)
                if walk(dep):
                    return True
                path.pop()
        return False

    return path if walk(start) else None


def find_cycle(graph: Graph) -> list[str] | None:
    """One cycle, starting at the smallest node that lies on any cycle (README.md)."""
    for node in sorted(graph.nodes):
        cycle = _path_back(graph, node)
        if cycle is not None:
            return cycle
    return None


def _raise_cycle(graph: Graph) -> None:
    cycle = find_cycle(graph)
    if cycle is None:  # pragma: no cover - Kahn left nodes, so a cycle exists
        raise AssertionError("unordered nodes without a cycle")
    raise CycleError(cycle)


def build_order(graph: Graph) -> list[str]:
    remaining = {node: len(graph.deps(node)) for node in graph.nodes}
    ready = [node for node, count in remaining.items() if count == 0]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        node = heapq.heappop(ready)
        order.append(node)
        for dependent in graph.dependents(node):
            remaining[dependent] -= 1
            if remaining[dependent] == 0:
                heapq.heappush(ready, dependent)
    if len(order) != len(graph):
        _raise_cycle(graph)
    return order


def build_levels(graph: Graph) -> list[list[str]]:
    remaining = {node: len(graph.deps(node)) for node in graph.nodes}
    level = sorted(node for node, count in remaining.items() if count == 0)
    levels: list[list[str]] = []
    placed = 0
    while level:
        levels.append(level)
        placed += len(level)
        following = []
        for node in level:
            for dependent in graph.dependents(node):
                remaining[dependent] -= 1
                if remaining[dependent] == 0:
                    following.append(dependent)
        level = sorted(following)
    if placed != len(graph):
        _raise_cycle(graph)
    return levels
