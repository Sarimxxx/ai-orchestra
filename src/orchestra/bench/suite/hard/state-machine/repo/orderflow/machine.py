"""Order state machine execution engine."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from orderflow.actions import run_hooks
from orderflow.errors import ActionFailed, TransitionError
from orderflow.guards import select_transition
from orderflow.models import Order, Transition

HookFn = Callable[[Order, "StateMachine"], None]


class StateMachine:
    def __init__(
        self,
        initial_transitions: Iterable[Transition] = (),
        *,
        max_chain: int = 16,
    ) -> None:
        self._transitions: list[Transition] = []
        self._on_enter: dict[str, list[HookFn]] = {}
        self._on_exit: dict[str, list[HookFn]] = {}
        self.max_chain = max_chain
        for trans in initial_transitions:
            self.add_transition(trans)

    def add_transition(self, transition: Transition) -> None:
        if transition.internal and transition.source != transition.target:
            raise TransitionError("internal transition must have source == target")
        self._transitions.append(transition)

    def on_enter(self, state: str, hook: HookFn) -> None:
        self._on_enter.setdefault(state, []).append(hook)

    def on_exit(self, state: str, hook: HookFn) -> None:
        self._on_exit.setdefault(state, []).append(hook)

    def trigger(self, order: Order, event: str) -> str:
        snapshot = order.shallow_snapshot()
        trans = select_transition(self._transitions, order, event)
        try:
            run_hooks(self._on_exit.get(trans.source, ()), order, self)
            if trans.action is not None:
                trans.action(order)
            order.state = trans.target
            order.history.append((trans.source, trans.event, trans.target))
            run_hooks(self._on_enter.get(trans.target, ()), order, self)
        except Exception as exc:
            order.restore_from(snapshot)
            raise ActionFailed(str(exc)) from exc
        return order.state
