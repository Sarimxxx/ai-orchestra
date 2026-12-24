"""Hook execution helpers and diagnostic formatting."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from orderflow.models import Order


def run_hooks(
    hooks: Sequence[Callable[..., Any]],
    order: Order,
    machine: Any,
) -> None:
    """Invoke state entry/exit hooks in registration order."""
    for hook in hooks:
        hook(order, machine)


def format_history(order: Order) -> str:
    """Format an order's transition history as a readable arrow sequence."""
    if not order.history:
        return order.state
    steps = [order.history[0][0]]
    for _src, event, dst in order.history:
        steps.append(f"--{event}--> {dst}")
    return " ".join(steps)


def summarize_order(order: Order) -> dict[str, Any]:
    """Return a JSON-friendly summary of an order for audit logging."""
    total_qty = sum(int(item.get("qty", 0)) for item in order.items)
    return {
        "order_id": order.order_id,
        "state": order.state,
        "item_count": len(order.items),
        "total_qty": total_qty,
        "transitions": len(order.history),
    }


def available_events(transitions: Sequence[Any], state: str) -> list[str]:
    """List distinct event names registered from ``state`` in registration order."""
    seen: list[str] = []
    for trans in transitions:
        if trans.source == state and trans.event not in seen:
            seen.append(trans.event)
    return seen


def validate_transition_table(transitions: Sequence[Any]) -> list[str]:
    """Return human-readable warnings for unusual transition definitions."""
    warnings: list[str] = []
    by_key: dict[tuple[str, str], int] = {}
    for trans in transitions:
        key = (trans.source, trans.event)
        by_key[key] = by_key.get(key, 0) + 1
        if trans.internal and trans.source != trans.target:
            warnings.append(
                f"internal transition {trans.source!r}->{trans.target!r} on {trans.event!r}"
            )
    for (source, event), count in sorted(by_key.items()):
        if count > 1:
            warnings.append(f"{count} guarded transitions share ({source!r}, {event!r})")
    return warnings


def states_in_table(transitions: Sequence[Any]) -> list[str]:
    """Return sorted distinct state names referenced as source or target."""
    names: set[str] = set()
    for trans in transitions:
        names.add(trans.source)
        names.add(trans.target)
    return sorted(names)


def transitions_for_event(transitions: Sequence[Any], event: str) -> list[Any]:
    """Return all registered transitions handling ``event`` in registration order."""
    return [trans for trans in transitions if trans.event == event]


def has_rollback_hook(transitions: Sequence[Any], source: str, event: str) -> bool:
    """Return ``True`` if any transition for ``(source, event)`` defines a rollback."""
    return any(
        trans.source == source and trans.event == event and trans.rollback is not None
        for trans in transitions
    )
