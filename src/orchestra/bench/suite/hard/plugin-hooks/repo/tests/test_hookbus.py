from hookbus import HookBus, PluginSpec


def test_basic_emit_by_priority():
    bus = HookBus()
    calls = []
    bus.register(PluginSpec("b", "save", lambda x: (calls.append("b"), x + 1)[1], priority=10))
    bus.register(PluginSpec("a", "save", lambda x: (calls.append("a"), x + 2)[1], priority=1))
    results = bus.emit("save", 5)
    assert calls == ["a", "b"]
    assert [r.value for r in results] == [7, 6]


def test_basic_waterfall():
    bus = HookBus()
    bus.register(PluginSpec("add", "calc", lambda v: v + 1, priority=1))
    bus.register(PluginSpec("mul", "calc", lambda v: v * 3, priority=2))
    out, results = bus.waterfall("calc", 2)
    assert out == 9
    assert all(r.ok for r in results)
