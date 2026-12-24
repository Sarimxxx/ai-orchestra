import pytest

from hookbus import CycleError, HookBus, HookRegistry, PluginSpec


# README.md: "Each before=(\"other\",) adds a directed edge spec -> other. Each after=(\"other\",) adds a directed edge other -> spec. References to plugin names that are not currently registered for that hook are silently ignored."
def test_before_after_ordering_ignores_missing_targets():
    reg = HookRegistry()
    reg.register(PluginSpec("c", "h", lambda: "c", priority=1, after=("a", "missing")))
    reg.register(PluginSpec("a", "h", lambda: "a", priority=50, before=("b", "ghost")))
    reg.register(PluginSpec("b", "h", lambda: "b", priority=10))
    # a must precede both c and b; between b(10) and c(1), c wins by priority
    assert [p.name for p in reg.resolve("h")] == ["a", "c", "b"]


# README.md: "Among all plugins whose dependencies are currently satisfied (in-degree 0), pick the next one using a min-heap keyed by (priority, registration_seq)"
def test_topological_tie_break_by_priority_then_registration_seq():
    reg = HookRegistry()
    reg.register(PluginSpec("first", "h", lambda: 1, priority=10))
    reg.register(PluginSpec("second", "h", lambda: 2, priority=5))
    reg.register(PluginSpec("third", "h", lambda: 3, priority=5))
    reg.register(PluginSpec("fourth", "h", lambda: 4, priority=10))
    assert [p.name for p in reg.resolve("h")] == ["second", "third", "first", "fourth"]


# README.md: "Self-dependencies (before or after naming itself) or multi-node cycles raise CycleError."
def test_dependency_cycles_raise_cycle_error():
    reg = HookRegistry()
    reg.register(PluginSpec("a", "h", lambda: 1, before=("b",)))
    reg.register(PluginSpec("b", "h", lambda: 2, before=("a",)))
    with pytest.raises(CycleError):
        reg.resolve("h")

    reg2 = HookRegistry()
    reg2.register(PluginSpec("self", "h", lambda: 1, after=("self",)))
    with pytest.raises(CycleError):
        reg2.resolve("h")


# README.md: "if unregister(hook, name) is called while a dispatch is running, any plugin instance (by exact (hook, name, registration_seq)) removed before its turn must be skipped in that active dispatch (no HookResult emitted for it)."
def test_unregister_and_reregister_same_name_during_dispatch():
    bus = HookBus()
    calls = []

    def killer():
        calls.append("killer")
        bus.unregister("h", "target")
        bus.register(PluginSpec("target", "h", lambda: calls.append("new-target"), priority=2))
        bus.register(PluginSpec("late", "h", lambda: calls.append("late"), priority=3))
        return "ok"

    bus.register(PluginSpec("killer", "h", killer, priority=1, once=True))
    bus.register(PluginSpec("target", "h", lambda: calls.append("old-target"), priority=2))

    results = bus.emit("h")
    assert calls == ["killer"]
    assert [r.name for r in results] == ["killer"]

    # Next dispatch runs the newly registered target and late plugins
    calls.clear()
    bus.emit("h")
    assert calls == ["new-target", "late"]


# README.md: "unregister a once plugin immediately before calling its function, so that if it raises an exception or triggers a re-entrant dispatch of the same hook, it is never invoked twice."
def test_once_plugin_unregistered_before_call_and_on_reentrancy_and_error():
    bus = HookBus()
    calls = []

    def reentry():
        calls.append("once-reentry")
        inner_results.extend(bus.emit("h"))
        return "done"

    def fail_once():
        calls.append("once-fail")
        raise RuntimeError("boom")

    inner_results = []
    bus.register(PluginSpec("re", "h", reentry, priority=1, once=True))
    bus.register(PluginSpec("bad", "h", fail_once, priority=2, once=True))
    bus.register(PluginSpec("steady", "h", lambda: calls.append("steady"), priority=3))

    results = bus.emit("h")
    assert calls.count("once-reentry") == 1
    assert calls.count("once-fail") == 1
    assert calls.count("steady") == 2
    assert any(r.name == "bad" and not r.ok and isinstance(r.error, RuntimeError) for r in inner_results)
    assert not any(r.name == "bad" for r in results)


# README.md: "If a plugin raises a subclass of Exception: Catch it and record HookResult(name=spec.name, ok=False, value=None, error=exc). Continue executing all remaining plugins"
def test_exception_isolated_and_base_exception_propagates():
    bus = HookBus()
    calls = []

    def bad():
        calls.append("bad")
        raise ValueError("oops")

    bus.register(PluginSpec("a", "h", bad, priority=1))
    bus.register(PluginSpec("b", "h", lambda: (calls.append("b"), 42)[1], priority=2))
    results = bus.emit("h")
    assert calls == ["bad", "b"]
    assert results[0].name == "a" and results[0].ok is False and isinstance(results[0].error, ValueError)
    assert results[1].name == "b" and results[1].ok is True and results[1].value == 42

    bus2 = HookBus()
    bus2.register(PluginSpec("sys", "h", lambda: (_ for _ in ()).throw(SystemExit(3)), priority=1))
    bus2.register(PluginSpec("after", "h", lambda: calls.append("nope"), priority=2))
    with pytest.raises(SystemExit):
        bus2.emit("h")


# README.md: "When a plugin succeeds, its return value (including an explicit None!) becomes the new current value ... When a plugin raises an Exception, record HookResult(ok=False, error=exc) and keep the previous valid current value"
def test_waterfall_keeps_explicit_none_and_skips_failed_value():
    bus = HookBus()
    bus.register(PluginSpec("p1", "w", lambda v: v + 10, priority=1))
    bus.register(PluginSpec("p2", "w", lambda v: (_ for _ in ()).throw(RuntimeError("fail")), priority=2))
    bus.register(PluginSpec("p3", "w", lambda v: None if v == 15 else -1, priority=3))
    bus.register(PluginSpec("p4", "w", lambda v: "was-none" if v is None else "not-none", priority=4))

    final, results = bus.waterfall("w", 5)
    assert final == "was-none"
    assert [r.ok for r in results] == [True, False, True, True]
    assert isinstance(results[1].error, RuntimeError)


# README.md: "calling emit() or waterfall() from inside a hook callback works cleanly with its own independent snapshot and plan, while respecting the live registry"
def test_reentrant_emit_isolates_snapshots_and_live_unregister():
    bus = HookBus()
    seen = []

    def outer_first(depth):
        seen.append(f"first:{depth}")
        if depth == 0:
            bus.emit("h", 1)
            bus.unregister("h", "second")

    bus.register(PluginSpec("first", "h", outer_first, priority=1))
    bus.register(PluginSpec("second", "h", lambda d: seen.append(f"second:{d}"), priority=2))
    bus.emit("h", 0)
    # Inner emit ran second:1, then outer unregistered second before outer reached it
    assert seen == ["first:0", "first:1", "second:1"]
