import pytest

from orderflow import (
    ActionFailed,
    GuardRejected,
    Order,
    StateMachine,
    Transition,
    TransitionError,
)


# README.md: "Multiple transitions may share (source, event). Evaluate them in registration order: The first transition whose guard is None or returns truthy is selected."
def test_multiple_guarded_transitions_in_registration_order():
    sm = StateMachine(
        [
            Transition("new", "submit", "vip", guard=lambda o: o.metadata.get("tier") == "vip"),
            Transition("new", "submit", "manual", guard=lambda o: o.metadata.get("amount", 0) > 100),
            Transition("new", "submit", "auto"),
        ]
    )
    o1 = Order("1", "new", metadata={"tier": "vip", "amount": 500})
    o2 = Order("2", "new", metadata={"tier": "std", "amount": 200})
    o3 = Order("3", "new", metadata={"tier": "std", "amount": 10})
    assert sm.trigger(o1, "submit") == "vip"
    assert sm.trigger(o2, "submit") == "manual"
    assert sm.trigger(o3, "submit") == "auto"


# README.md: "If at least one transition matched (source, event) but all guards returned falsy, raise GuardRejected (running no hooks). If no transition matched (source, event), raise TransitionError."
def test_guard_rejected_vs_missing_transition():
    hooks = []
    sm = StateMachine(
        [Transition("new", "pay", "paid", guard=lambda o: o.metadata.get("ok", False))]
    )
    sm.on_exit("new", lambda o, m: hooks.append("exit"))
    order = Order("1", "new", metadata={"ok": False})
    with pytest.raises(GuardRejected):
        sm.trigger(order, "pay")
    assert hooks == []
    assert order.state == "new"
    with pytest.raises(TransitionError):
        sm.trigger(order, "ship")


# README.md: "Internal (internal=True, requires source == target): run action(order) -> append (source, event, target) to order.history. Do not run on_exit or on_enter."
def test_internal_vs_external_self_transition():
    log = []
    sm = StateMachine(
        [
            Transition(
                "paid",
                "note",
                "paid",
                internal=True,
                action=lambda o: log.append("action:note"),
            ),
            Transition(
                "paid",
                "reauth",
                "paid",
                internal=False,
                action=lambda o: log.append("action:reauth"),
            ),
        ]
    )
    sm.on_exit("paid", lambda o, m: log.append("exit:paid"))
    sm.on_enter("paid", lambda o, m: log.append("enter:paid"))
    order = Order("1", "paid")
    sm.trigger(order, "note")
    assert log == ["action:note"]
    log.clear()
    sm.trigger(order, "reauth")
    assert log == ["exit:paid", "action:reauth", "enter:paid"]
    with pytest.raises(TransitionError):
        sm.add_transition(Transition("paid", "bad", "shipped", internal=True))


# README.md: "Calling machine.trigger(order, next_event) from inside an on_enter hook must not execute next_event immediately. Instead, enqueue (order, next_event) FIFO and run it only after all on_enter hooks of the current transition have finished."
def test_reentrant_trigger_runs_fifo_after_all_on_enter_hooks():
    log = []
    sm = StateMachine(
        [
            Transition("new", "pay", "paid"),
            Transition("paid", "reserve", "reserved"),
            Transition("reserved", "notify", "notified"),
        ],
        max_chain=5,
    )

    def enter_paid_1(o, m):
        log.append("enter_paid_1")
        if len(log) < 20:
            m.trigger(o, "reserve")

    def enter_paid_2(o, m):
        log.append("enter_paid_2")

    def enter_reserved(o, m):
        log.append("enter_reserved")
        if len(log) < 20:
            m.trigger(o, "notify")

    sm.on_enter("paid", enter_paid_1)
    sm.on_enter("paid", enter_paid_2)
    sm.on_enter("reserved", enter_reserved)
    sm.on_enter("notified", lambda o, m: log.append("enter_notified"))

    order = Order("1", "new")
    final = sm.trigger(order, "pay")
    assert final == "notified"
    assert log == ["enter_paid_1", "enter_paid_2", "enter_reserved", "enter_notified"]
    assert order.history == [
        ("new", "pay", "paid"),
        ("paid", "reserve", "reserved"),
        ("reserved", "notify", "notified"),
    ]


# README.md: "Before the outermost trigger() starts, capture a deep snapshot of order (state, items, metadata, history)."
def test_failed_hook_rolls_back_nested_items_and_metadata_in_place():
    sm = StateMachine(
        [
            Transition(
                "new",
                "pay",
                "paid",
                action=lambda o: (
                    o.items[0].update({"qty": 99}),
                    o.metadata["nested"].append("dirty"),
                ),
            )
        ]
    )

    def boom(o, m):
        raise RuntimeError("payment gateway timeout")

    sm.on_enter("paid", boom)
    order = Order(
        "1",
        "new",
        items=[{"sku": "book", "qty": 1}],
        metadata={"nested": ["clean"]},
    )
    with pytest.raises(ActionFailed) as info:
        sm.trigger(order, "pay")
    assert isinstance(info.value.__cause__, RuntimeError)
    assert order.state == "new"
    assert order.items == [{"sku": "book", "qty": 1}]
    assert order.metadata == {"nested": ["clean"]}
    assert order.history == []


# README.md: "Run the rollback(order) callback of every transition whose action already succeeded during this outermost trigger(), in reverse execution order."
def test_chained_failure_runs_rollbacks_in_reverse_and_clears_queue():
    log = []

    def fail_third(o):
        log.append("action:3:fail")
        raise ValueError("insufficient stock")

    sm = StateMachine(
        [
            Transition(
                "s0",
                "e1",
                "s1",
                action=lambda o: log.append("action:1"),
                rollback=lambda o: log.append("rollback:1"),
            ),
            Transition(
                "s1",
                "e2",
                "s2",
                action=lambda o: log.append("action:2"),
                rollback=lambda o: log.append("rollback:2"),
            ),
            Transition(
                "s2",
                "e3",
                "s3",
                action=fail_third,
                rollback=lambda o: log.append("rollback:3"),
            ),
            Transition(
                "s3",
                "e4",
                "s4",
                action=lambda o: log.append("action:4"),
            ),
        ]
    )
    sm.on_enter("s1", lambda o, m: (m.trigger(o, "e2"), m.trigger(o, "e3")) if len(log) < 20 else None)
    sm.on_enter("s2", lambda o, m: m.trigger(o, "e4") if len(log) < 20 else None)

    order = Order("1", "s0")
    with pytest.raises(ActionFailed):
        sm.trigger(order, "e1")
    assert order.state == "s0"
    assert order.history == []
    assert log == ["action:1", "action:2", "action:3:fail", "rollback:2", "rollback:1"]


# README.md: "If a rollback callback itself raises an exception, continue running the remaining rollback callbacks (still in reverse order) and still restore the order snapshot."
def test_rollback_exception_does_not_skip_prior_rollbacks():
    log = []

    def bad_rollback(o):
        log.append("rollback:2:boom")
        raise RuntimeError("cleanup failed")

    sm = StateMachine(
        [
            Transition(
                "s0",
                "e1",
                "s1",
                action=lambda o: o.metadata.update({"a": 1}),
                rollback=lambda o: log.append("rollback:1"),
            ),
            Transition(
                "s1",
                "e2",
                "s2",
                action=lambda o: o.metadata.update({"b": 2}),
                rollback=bad_rollback,
            ),
        ]
    )
    sm.on_enter("s1", lambda o, m: m.trigger(o, "e2"))
    sm.on_enter("s2", lambda o, m: (_ for _ in ()).throw(RuntimeError("enter failed")))
    order = Order("1", "s0")
    with pytest.raises(ActionFailed):
        sm.trigger(order, "e1")
    assert log == ["rollback:2:boom", "rollback:1"]
    assert order.state == "s0"
    assert order.metadata == {}


# README.md: "If the total number of transitions executed during a single outermost trigger() call would exceed max_chain, raise TransitionError (and roll back everything from the outermost trigger())."
def test_max_chain_exceeded_rolls_back_and_raises_transition_error():
    sm = StateMachine(
        [Transition("a", "loop", "a", action=lambda o: o.metadata.__setitem__("n", o.metadata.get("n", 0) + 1))],
        max_chain=3,
    )
    sm.on_enter("a", lambda o, m: m.trigger(o, "loop") if o.metadata.get("n", 0) < 10 else None)
    order = Order("1", "a", metadata={"n": 0})
    with pytest.raises(TransitionError):
        sm.trigger(order, "loop")
    assert order.state == "a"
    assert order.metadata == {"n": 0}
    assert order.history == []


# README.md: "If a queued transition raised GuardRejected or TransitionError, re-raise that exception after rollback."
def test_queued_guard_rejection_rolls_back_and_preserves_exception():
    rollbacks = []
    sm = StateMachine(
        [
            Transition(
                "s0",
                "e1",
                "s1",
                action=lambda o: o.metadata.update({"step": 1}),
                rollback=lambda o: rollbacks.append("rb1"),
            ),
            Transition("s1", "e2", "s2", guard=lambda o: False),
        ]
    )
    sm.on_enter("s1", lambda o, m: m.trigger(o, "e2"))
    order = Order("1", "s0")
    with pytest.raises(GuardRejected):
        sm.trigger(order, "e1")
    assert order.state == "s0"
    assert order.metadata == {}
    assert rollbacks == ["rb1"]
