"""Dependency graph helpers."""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping


def direct_dependents(job_id: str, children: Mapping[str, set[str]]) -> set[str]:
    """Return immediate 1-hop dependents of ``job_id`` only.

    WARNING: This helper does NOT traverse transitive dependents and MUST NOT
    be used for failure or cancellation cascading.
    """
    return set(children.get(job_id, ()))


def transitive_dependents(job_id: str, children: Mapping[str, set[str]]) -> list[str]:
    """Return all transitive dependents of ``job_id`` in BFS order."""
    seen: set[str] = set()
    queue: deque[str] = deque(sorted(children.get(job_id, ())))
    order: list[str] = []
    while queue:
        cur = queue.popleft()
        if cur in seen:
            continue
        seen.add(cur)
        order.append(cur)
        for nxt in sorted(children.get(cur, ())):
            if nxt not in seen:
                queue.append(nxt)
    return order


def would_create_cycle(job_id: str, deps: tuple[str, ...], children: Mapping[str, set[str]]) -> bool:
    """Return True if adding ``job_id`` depending on ``deps`` introduces a cycle."""
    if job_id in deps:
        return True
    descendants = set(transitive_dependents(job_id, children))
    return any(dep in descendants for dep in deps)


def all_downstream(job_id: str, children: Mapping[str, set[str]]) -> list[str]:
    """Alias returning every transitive downstream dependent of ``job_id``."""
    return transitive_dependents(job_id, children)
