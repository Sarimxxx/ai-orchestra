"""Shortest path computation (README.md, "Shortest path")."""

from __future__ import annotations

from math import inf

from pathfind.graph import Graph


class NegativeCycleError(ValueError):
    """Raised when a negative-weight cycle is reachable from the source node."""


def _reconstruct(prev: dict[str, str | None], target: str) -> list[str]:
    path: list[str] = []
    node: str | None = target
    while node is not None:
        path.append(node)
        node = prev.get(node)
    path.reverse()
    return path


def shortest_path(
    graph: Graph, source: str, target: str
) -> tuple[float, list[str]] | None:
    node_set = set(graph.nodes())
    if source not in node_set or target not in node_set:
        return None

    reachable = sorted(graph.reachable(source))
    edges: list[tuple[str, str, float]] = [
        (u, v, w) for u in reachable for v, w in graph.neighbors(u)
    ]

    dist: dict[str, float] = {u: inf for u in reachable}
    prev: dict[str, str | None] = {source: None}
    dist[source] = 0.0

    for _ in range(len(reachable) - 1):
        changed = False
        for u, v, w in edges:
            candidate = dist[u] + w
            if candidate < dist[v]:
                dist[v] = candidate
                prev[v] = u
                changed = True
        if not changed:
            break

    for u, v, w in edges:
        if dist[u] + w < dist[v]:
            raise NegativeCycleError(f"negative cycle reachable from {source!r}")

    if target not in dist:
        return None
    return dist[target], _reconstruct(prev, target)
