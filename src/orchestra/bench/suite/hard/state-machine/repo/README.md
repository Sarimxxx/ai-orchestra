# orderflow

Transactional order state machine with guards, entry/exit hooks, internal transitions, re-entrant events, and rollback.

## Public API

* `OrderError(Exception)` — base error.
* `TransitionError(OrderError)` — no transition defined for `(state, event)`, invalid transition definition, or re-entrant chain limit exceeded.
* `GuardRejected(OrderError)` — matching transitions existed for `(state, event)`, but every guard returned `False`.
* `ActionFailed(OrderError)` — a hook (`on_exit`, `action`, or `on_enter`) raised an exception; the original exception is chained as `__cause__`.
* `Order(order_id: str, state: str, items: list[dict[str, Any]] = ..., metadata: dict[str, Any] = ..., history: list[tuple[str, str, str]] = ...)`.
  * `Order.shallow_snapshot()` — diagnostic copy (NOT safe for rollback; shares mutable lists/dicts).
* `Transition(source: str, event: str, target: str, guard=None, action=None, rollback=None, internal: bool = False)`.
* `StateMachine(initial_transitions=(), *, max_chain: int = 16)`:
  * `add_transition(transition: Transition) -> None` (if `internal=True` and `source != target`, raise `TransitionError`)
  * `on_enter(state: str, hook: Callable[[Order, StateMachine], None]) -> None`
  * `on_exit(state: str, hook: Callable[[Order, StateMachine], None]) -> None`
  * `trigger(order: Order, event: str) -> str` (returns final `order.state` after any queued re-entrant transitions finish)

## Rules

1. **Transition selection**: Multiple transitions may share `(source, event)`. Evaluate them in **registration order**:
   * The first transition whose `guard` is `None` or returns truthy is selected.
   * If at least one transition matched `(source, event)` but all guards returned falsy, raise `GuardRejected` (running no hooks).
   * If no transition matched `(source, event)`, raise `TransitionError`.
   * If a guard itself raises an exception, propagate it as `ActionFailed` (with `__cause__`) and leave the order untouched.
2. **External vs internal transitions**:
   * External (`internal=False`, even if `source == target`): run `on_exit(source)` hooks (in registration order) -> `action(order)` -> set `order.state = target` & append `(source, event, target)` to `order.history` -> run `on_enter(target)` hooks (in registration order).
   * Internal (`internal=True`, requires `source == target`): run `action(order)` -> append `(source, event, target)` to `order.history`. Do **not** run `on_exit` or `on_enter`.
3. **Run-to-completion (RTC) re-entrancy**:
   * Calling `machine.trigger(order, next_event)` from inside an `on_enter` hook must **not** execute `next_event` immediately. Instead, enqueue `(order, next_event)` FIFO and run it only **after** all `on_enter` hooks of the current transition have finished.
   * If the total number of transitions executed during a single outermost `trigger()` call would exceed `max_chain`, raise `TransitionError` (and roll back everything from the outermost `trigger()`).
4. **Transactional rollback**:
   * Before the outermost `trigger()` starts, capture a **deep** snapshot of `order` (`state`, `items`, `metadata`, `history`).
   * If any `on_exit`, `action`, `on_enter`, or queued re-entrant transition fails (including `GuardRejected` or `TransitionError` from a queued re-entrant event):
     1. Run the `rollback(order)` callback of every transition whose `action` already **succeeded** during this outermost `trigger()`, in **reverse** execution order.
     2. Restore `order.state`, `order.items`, `order.metadata`, and `order.history` in place from the deep snapshot so all nested mutations are undone.
     3. Clear any remaining queued re-entrant events.
     4. If the failure came from a hook/action/guard exception (not already `OrderError`), wrap and raise `ActionFailed(...) from exc`. If a queued transition raised `GuardRejected` or `TransitionError`, re-raise that exception after rollback.
   * If a rollback callback itself raises an exception, continue running the remaining rollback callbacks (still in reverse order) and still restore the order snapshot.
