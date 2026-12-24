"""Shortest path computation (README.md, "Shortest path")."""

from __future__ import annotations

import heapq

from pathfind.graph import Graph


class NegativeCycleError(ValueError):
    """Raised when a negative-weight cycle is reachable from the source node."""


def _reconstruct(
    prev: dict[str, str | None], target: str
) -> list[str]:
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

    dist: dict[str, float] = {source: 0.0}
    prev: dict[str, str | None] = {source: None}
    heap: list[tuple[float, str]] = [(0.0, source)]
    settled: set[str] = set()

    while heap:
        cost, node = heapq.heappop(heap)
        if node in settled:
            continue
        settled.add(node)
        if node == target:
            return cost, _reconstruct(prev, target)
        for nxt, weight in graph.neighbors(node):
            candidate = cost + weight
            if nxt not in dist or candidate < dist[nxt]:
                dist[nxt] = candidate
                prev[nxt] = node
                heapq.heappush(heap, (candidate, nxt))

    return None
