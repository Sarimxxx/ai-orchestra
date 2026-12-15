import pytest

from events import EmitError, EventBus


def test_self_unsubscribe_does_not_skip_others():
    bus = EventBus()
    calls = []
    holder = {}

    def first(_):
        calls.append("first")
        holder["off"]()

    holder["off"] = bus.subscribe("e", first)
    bus.subscribe("e", lambda _: calls.append("second"))
    bus.subscribe("e", lambda _: calls.append("third"))
    assert bus.emit("e") == 3
    assert calls == ["first", "second", "third"]
    calls.clear()
    assert bus.emit("e") == 2
    assert calls == ["second", "third"]


def test_new_subscribers_wait_for_the_next_emit():
    bus = EventBus()
    calls = []

    def adder(_):
        calls.append("adder")
        bus.subscribe("e", lambda _: calls.append("late"))

    bus.subscribe("e", adder)
    assert bus.emit("e") == 1
    assert calls == ["adder"]


def test_errors_are_collected():
    bus = EventBus()
    calls = []
    boom = RuntimeError("boom")
    bad = KeyError("bad")

    def fail_with(exc):
        def handler(_):
            raise exc

        return handler

    bus.subscribe("e", fail_with(boom))
    bus.subscribe("e", lambda _: calls.append("ran"))
    bus.subscribe("e", fail_with(bad))
    with pytest.raises(EmitError) as info:
        bus.emit("e")
    assert info.value.errors == [boom, bad]
    assert calls == ["ran"]


def test_double_unsubscribe_and_unknown_event():
    bus = EventBus()
    off = bus.subscribe("e", lambda _: None)
    off()
    off()
    assert bus.emit("e") == 0
    assert bus.emit("nothing") == 0
