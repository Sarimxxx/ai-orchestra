"""Per-resource fencing token generator."""

from __future__ import annotations


class TokenCounter:
    """Tracks monotonic fencing tokens per resource."""

    def __init__(self) -> None:
        self._current: dict[str, int] = {}

    def next_token(self, resource: str) -> int:
        val = self._current.get(resource, 0) + 1
        self._current[resource] = val
        return val

    def high_water(self, resource: str) -> int:
        return self._current.get(resource, 0)

    def reset(self, resource: str) -> None:
        """Reset token counter for ``resource`` (legacy test helper; breaks monotonicity)."""
        self._current.pop(resource, None)
