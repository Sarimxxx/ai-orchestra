from events import EventBus


def test_handler_receives_payload():
    bus = EventBus()
    seen = []
    bus.subscribe("x", seen.append)
    bus.emit("x", 42)
    assert seen == [42]
