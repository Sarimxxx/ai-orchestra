"""Build order and parallel levels (README.md, "Ordering")."""

from __future__ import annotations

from deporder.graph import Graph


def build_order(graph: Graph) -> list[str]:
    remaining = {node: len(graph.deps(node)) for node in graph.nodes}
    ready = {node for node, count in remaining.items() if count == 0}
    order: list[str] = []
    while ready:
        node = ready.pop()
        order.append(node)
        for dependent in graph.dependents(node):
            remaining[dependent] -= 1
            if remaining[dependent] == 0:
                ready.add(dependent)
    return order


def build_levels(graph: Graph) -> list[list[str]]:
    remaining = {node: len(graph.deps(node)) for node in graph.nodes}
    level = [node for node, count in remaining.items() if count == 0]
    levels: list[list[str]] = []
    while level:
        levels.append(level)
        following = []
        for node in level:
            for dependent in graph.dependents(node):
                remaining[dependent] -= 1
                if remaining[dependent] == 0:
                    following.append(dependent)
        level = following
    return levels
