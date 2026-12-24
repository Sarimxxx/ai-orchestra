import pytest

from tagcache import ManualClock, TagCache


# README.md: "set() on an existing key refreshes its LRU recency and replaces its tag set completely: tags removed on overwrite must no longer match or invalidate that key."
def test_overwrite_replaces_tags_without_ghost_links():
    clock = ManualClock()
    cache = TagCache(clock)
    cache.set("k", "v1", tags=["old", "shared"])
    cache.set("k", "v2", tags=["new"])
    assert cache.tags_of("k") == frozenset({"new"})
    assert cache.invalidate_tag("old") == 0
    assert cache.get("k") == "v2"
    assert cache.invalidate_tag("shared") == 0
    assert cache.invalidate_tag("new") == 1
    assert cache.get("k") is None


# README.md: "Expired entries never count toward max_size: purge expired entries before evicting the least-recently-used live entry."
def test_expired_entries_are_purged_before_lru_eviction():
    clock = ManualClock()
    cache = TagCache(clock, max_size=2)
    cache.set("short", "v1", ttl=5.0, tags=["t"])
    cache.set("long", "v2", ttl=50.0, tags=["t"])
    clock.advance(5.0)
    cache.set("new", "v3", ttl=50.0)
    assert cache.keys() == ["long", "new"]
    assert cache.get("long") == "v2"
    assert cache.get("new") == "v3"
    assert cache.invalidate_tag("t") == 1


# README.md: "get() on a live key refreshes its LRU recency (moves it to most-recently-used) and increments hits. keys() and tags_of() do not refresh LRU recency."
def test_keys_and_tags_of_do_not_refresh_lru():
    clock = ManualClock()
    cache = TagCache(clock, max_size=2)
    cache.set("a", 1, tags=["ta"])
    cache.set("b", 2, tags=["tb"])
    assert cache.keys() == ["a", "b"]
    assert cache.tags_of("a") == frozenset({"ta"})
    cache.set("c", 3)
    assert cache.keys() == ["b", "c"]
    assert cache.get("b") == 2
    cache.set("d", 4)
    assert cache.keys() == ["b", "d"]


# README.md: "invalidate_tag(tag) removes every live entry currently carrying tag, cleans up all of their tag links (including other tags on those keys), and returns the number of live entries removed."
def test_invalidate_tag_skips_expired_and_cleans_other_tags():
    clock = ManualClock()
    cache = TagCache(clock)
    cache.set("exp", 1, ttl=2.0, tags=["g", "other"])
    cache.set("live", 2, ttl=20.0, tags=["g", "other"])
    clock.advance(2.0)
    assert cache.invalidate_tag("g") == 1
    assert cache.invalidate_tag("other") == 0
    assert cache.keys() == []


# README.md: "if an inner with cache.transaction(): exits via an exception, only the inner transaction's changes are discarded; the outer transaction's changes remain intact."
def test_nested_transaction_inner_rollback_preserves_outer():
    clock = ManualClock()
    cache = TagCache(clock)
    cache.set("base", "0", tags=["t"])
    with cache.transaction():
        cache.set("outer", "1", tags=["t"])
        with pytest.raises(RuntimeError):
            with cache.transaction():
                cache.set("inner", "2", tags=["t"])
                cache.invalidate_tag("t")
                raise RuntimeError("inner abort")
        assert cache.get("base") == "0"
        assert cache.get("outer") == "1"
        assert cache.get("inner") is None
        assert cache.tags_of("outer") == frozenset({"t"})
    assert cache.get("base") == "0"
    assert cache.get("outer") == "1"
    assert cache.invalidate_tag("t") == 2


# README.md: "if an inner transaction exits normally, its changes merge into the outer transaction (not directly into the base cache)."
# README.md: "if the outer transaction exits via an exception, both outer and committed-inner changes are discarded."
def test_nested_transaction_outer_rollback_reverts_committed_inner():
    clock = ManualClock()
    cache = TagCache(clock)
    cache.set("k", "base", tags=["t1"])
    with pytest.raises(ValueError):
        with cache.transaction():
            cache.set("outer", "o", tags=["t1"])
            with cache.transaction():
                cache.set("k", "inner", tags=["t2"])
                cache.set("inner", "i", tags=["t2"])
            assert cache.get("k") == "inner"
            assert cache.get("inner") == "i"
            raise ValueError("outer abort")
    assert cache.get("k") == "base"
    assert cache.get("outer") is None
    assert cache.get("inner") is None
    assert cache.tags_of("k") == frozenset({"t1"})
    assert cache.invalidate_tag("t2") == 0
    assert cache.invalidate_tag("t1") == 1


# README.md: "if clock advances during a transaction and a base entry expires, rolling back the transaction must not resurrect that expired entry."
def test_transaction_rollback_does_not_resurrect_expired_entries():
    clock = ManualClock(0.0)
    cache = TagCache(clock)
    cache.set("temp", "v", ttl=5.0, tags=["t"])
    with pytest.raises(RuntimeError):
        with cache.transaction():
            cache.set("temp", "v2", ttl=100.0, tags=["t"])
            clock.advance(5.0)
            raise RuntimeError("abort")
    assert cache.get("temp") is None
    assert cache.keys() == []
    assert cache.invalidate_tag("t") == 0


# README.md: "calling invalidate_tag(\"t\") and then set(\"k\", \"v\", tags=(\"t\",)) inside a transaction removes previously tagged keys and keeps the newly set key \"k\" on commit."
def test_invalidate_then_reset_same_tag_in_transaction():
    clock = ManualClock()
    cache = TagCache(clock)
    cache.set("old1", 1, tags=["t"])
    cache.set("old2", 2, tags=["t"])
    with cache.transaction():
        assert cache.invalidate_tag("t") == 2
        cache.set("new1", 3, tags=["t"])
    assert cache.keys() == ["new1"]
    assert cache.get("old1") is None
    assert cache.get("new1") == 3
    assert cache.tags_of("new1") == frozenset({"t"})


# README.md: "hits and misses are not rolled back when a transaction exits with an exception."
def test_stats_are_monotonic_across_rollback():
    clock = ManualClock()
    cache = TagCache(clock)
    cache.set("a", 1)
    with pytest.raises(RuntimeError):
        with cache.transaction():
            assert cache.get("a") == 1
            assert cache.get("missing") is None
            raise RuntimeError("rollback")
    assert cache.stats() == {"hits": 1, "misses": 1}


# README.md: "passing invalid ttl to set() raises ValueError without altering the cache or active transaction."
def test_invalid_ttl_and_negative_clock_advance():
    clock = ManualClock()
    cache = TagCache(clock)
    cache.set("a", 1)
    for bad in (0, -1, float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            cache.set("a", 2, ttl=bad)
    assert cache.get("a") == 1
    with pytest.raises(ValueError):
        clock.advance(-0.5)
