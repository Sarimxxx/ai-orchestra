from tagcache import ManualClock, TagCache


def test_basic_set_get_and_ttl():
    clock = ManualClock(0.0)
    cache = TagCache(clock)
    cache.set("a", 1, ttl=10.0, tags=["users"])
    assert cache.get("a") == 1
    assert cache.tags_of("a") == frozenset({"users"})
    clock.advance(10.0)
    assert cache.get("a") is None
    assert cache.stats() == {"hits": 1, "misses": 1}


def test_single_transaction_rollback():
    clock = ManualClock()
    cache = TagCache(clock)
    cache.set("k", "v1")
    try:
        with cache.transaction():
            cache.set("k", "v2")
            raise RuntimeError("abort")
    except RuntimeError:
        pass
    assert cache.get("k") == "v1"
