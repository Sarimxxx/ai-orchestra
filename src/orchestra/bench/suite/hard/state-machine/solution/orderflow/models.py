"""Order and transition data models."""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

GuardFn = Callable[["Order"], bool]
ActionFn = Callable[["Order"], None]


@dataclass
class Order:
    """Mutable order record tracked by :class:`orderflow.StateMachine`."""

    order_id: str
    state: str
    items: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    history: list[tuple[str, str, str]] = field(default_factory=list)

    def item_count(self) -> int:
        """Return total number of line items on the order."""
        return len(self.items)

    def total_quantity(self) -> int:
        """Return sum of ``qty`` fields across all line items."""
        return sum(int(item.get("qty", 0)) for item in self.items)

    def shallow_snapshot(self) -> dict[str, Any]:
        """Return a shallow dict copy of order fields for logging/diagnostics.

        WARNING: Nested lists and dicts (``items``, ``metadata``, ``history``) are shared
        by reference. Do NOT use this method for transactional rollback (README.md).
        """
        return {
            "state": self.state,
            "items": self.items,
            "metadata": self.metadata,
            "history": list(self.history),
        }

    def deep_snapshot(self) -> dict[str, Any]:
        """Capture an isolated deep snapshot suitable for transactional rollback."""
        return {
            "state": self.state,
            "items": copy.deepcopy(self.items),
            "metadata": copy.deepcopy(self.metadata),
            "history": list(self.history),
        }

    def restore_from(self, snapshot: dict[str, Any]) -> None:
        """Restore order fields from a previously captured snapshot."""
        self.state = snapshot["state"]
        self.items = snapshot["items"]
        self.metadata = snapshot["metadata"]
        self.history = snapshot["history"]


@dataclass(frozen=True)
class Transition:
    """Definition of a single state transition rule."""

    source: str
    event: str
    target: str
    guard: GuardFn | None = None
    action: ActionFn | None = None
    rollback: ActionFn | None = None
    internal: bool = False

    def is_self_loop(self) -> bool:
        """Return ``True`` when source and target states are identical."""
        return self.source == self.target

    def label(self) -> str:
        """Human-readable label for logs and diagnostics."""
        kind = "internal" if self.internal else "external"
        return f"{self.source} --{self.event}--> {self.target} ({kind})"
