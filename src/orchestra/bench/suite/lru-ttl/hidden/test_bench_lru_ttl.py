import pytest

from cachelib import LRUCache


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_entries_expire():
    clock = Clock()
    cache = LRUCache(3, ttl=10, clock=clock)
    cache.put("a", 1)
    clock.now += 9.9
    assert cache.get("a") == 1
    clock.now += 0.1
    assert cache.get("a", "gone") == "gone"
    assert "a" not in cache
    assert len(cache) == 0


def test_put_refreshes_but_get_does_not():
    clock = Clock()
    cache = LRUCache(3, ttl=10, clock=clock)
    cache.put("a", 1)
    clock.now += 6
    cache.get("a")
    cache.put("b", 2)
    clock.now += 5
    assert "a" not in cache
    assert cache.get("b") == 2
    cache.put("b", 3)
    clock.now += 9
    assert cache.get("b") == 3


def test_expired_entries_go_before_live_ones():
    clock = Clock()
    cache = LRUCache(2, ttl=10, clock=clock)
    cache.put("old", 1)
    clock.now += 5
    cache.put("live", 2)
    clock.now += 5
    cache.put("new", 3)
    assert cache.get("live") == 2
    assert cache.get("new") == 3
    assert len(cache) == 2


def test_len_ignores_expired():
    clock = Clock()
    cache = LRUCache(5, ttl=1, clock=clock)
    cache.put("a", 1)
    cache.put("b", 2)
    clock.now += 1
    cache.put("c", 3)
    assert len(cache) == 1


@pytest.mark.parametrize("ttl", [0, -1])
def test_bad_ttl(ttl):
    with pytest.raises(ValueError):
        LRUCache(2, ttl=ttl)


def test_without_ttl_nothing_expires():
    cache = LRUCache(2)
    cache.put("a", 1)
    assert cache.get("a") == 1
