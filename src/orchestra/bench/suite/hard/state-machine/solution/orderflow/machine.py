"""Order state machine execution engine."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable

from orderflow.actions import run_hooks
from orderflow.errors import ActionFailed, OrderError, TransitionError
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
        self._active = False
        self._queue: deque[tuple[Order, str]] = deque()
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
        if self._active:
            self._queue.append((order, event))
            return order.state

        snapshot = order.deep_snapshot()
        succeeded: list[tuple[Order, Transition]] = []
        self._active = True
        self._queue.clear()
        self._queue.append((order, event))
        executed = 0

        try:
            while self._queue:
                current_order, current_event = self._queue.popleft()
                executed += 1
                if executed > self.max_chain:
                    raise TransitionError(
                        f"re-entrant chain exceeded max_chain={self.max_chain}"
                    )
                trans = select_transition(self._transitions, current_order, current_event)
                if not trans.internal:
                    run_hooks(self._on_exit.get(trans.source, ()), current_order, self)
                if trans.action is not None:
                    trans.action(current_order)
                succeeded.append((current_order, trans))
                current_order.state = trans.target
                current_order.history.append((trans.source, trans.event, trans.target))
                if not trans.internal:
                    run_hooks(self._on_enter.get(trans.target, ()), current_order, self)
            return order.state
        except Exception as exc:
            self._queue.clear()
            for rb_order, rb_trans in reversed(succeeded):
                if rb_trans.rollback is not None:
                    try:
                        rb_trans.rollback(rb_order)
                    except Exception:
                        pass
            order.restore_from(snapshot)
            if isinstance(exc, OrderError):
                raise
            raise ActionFailed(str(exc)) from exc
        finally:
            self._queue.clear()
            self._active = False
