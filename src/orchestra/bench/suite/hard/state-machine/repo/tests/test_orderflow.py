from orderflow import Order, StateMachine, Transition


def test_basic_transition_flow():
    log = []
    sm = StateMachine(
        [
            Transition("new", "pay", "paid", action=lambda o: o.metadata.update({"paid": True})),
            Transition("paid", "ship", "shipped"),
        ]
    )
    sm.on_exit("new", lambda o, m: log.append("exit:new"))
    sm.on_enter("paid", lambda o, m: log.append("enter:paid"))

    order = Order("o1", "new")
    assert sm.trigger(order, "pay") == "paid"
    assert order.metadata == {"paid": True}
    assert order.history == [("new", "pay", "paid")]
    assert log == ["exit:new", "enter:paid"]
    assert sm.trigger(order, "ship") == "shipped"
