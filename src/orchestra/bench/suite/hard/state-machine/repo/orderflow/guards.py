"""Transition selection and guard evaluation."""

from __future__ import annotations

from collections.abc import Sequence

from orderflow.errors import ActionFailed, GuardRejected, TransitionError
from orderflow.models import Order, Transition


def select_transition(
    transitions: Sequence[Transition], order: Order, event: str
) -> Transition:
    """Select the first matching transition whose guard passes (README.md rule 1)."""
    candidates = [t for t in transitions if t.source == order.state and t.event == event]
    if not candidates:
        raise TransitionError(f"no transition from {order.state!r} on {event!r}")
    for trans in candidates:
        if trans.guard is None:
            return trans
        try:
            allowed = bool(trans.guard(order))
        except Exception as exc:
            raise ActionFailed(f"guard failed for {event!r}: {exc}") from exc
        if allowed:
            return trans
    raise TransitionError(f"all guards rejected {order.state!r} -> {event!r}")
