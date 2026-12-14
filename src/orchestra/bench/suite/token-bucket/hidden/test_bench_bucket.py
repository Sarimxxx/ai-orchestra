import pytest

from throttle import TokenBucket


class Clock:
    def __init__(self):
        self.now = 50.0

    def __call__(self):
        return self.now


def test_starts_full_and_drains():
    bucket = TokenBucket(rate=1, capacity=3, clock=Clock())
    assert bucket.try_acquire(2)
    assert bucket.try_acquire()
    assert not bucket.try_acquire()


def test_refills_continuously_up_to_capacity():
    clock = Clock()
    bucket = TokenBucket(rate=2, capacity=4, clock=clock)
    assert bucket.try_acquire(4)
    clock.now += 0.5
    assert bucket.try_acquire()
    assert not bucket.try_acquire()
    clock.now += 100
    assert bucket.try_acquire(4)
    assert not bucket.try_acquire()


def test_failed_acquire_takes_nothing():
    clock = Clock()
    bucket = TokenBucket(rate=1, capacity=3, clock=clock)
    assert bucket.try_acquire(2)
    assert not bucket.try_acquire(2)
    assert bucket.try_acquire(1)


def test_time_until():
    clock = Clock()
    bucket = TokenBucket(rate=4, capacity=8, clock=clock)
    assert bucket.time_until(8) == 0.0
    assert bucket.try_acquire(8)
    assert bucket.time_until(2) == pytest.approx(0.5)
    clock.now += 0.25
    assert bucket.time_until(2) == pytest.approx(0.25)


@pytest.mark.parametrize(("rate", "capacity"), [(0, 1), (1, 0), (-1, 5)])
def test_bad_construction(rate, capacity):
    with pytest.raises(ValueError):
        TokenBucket(rate, capacity, clock=Clock())


@pytest.mark.parametrize("n", [0, 4, -1])
def test_bad_amounts(n):
    bucket = TokenBucket(1, 3, clock=Clock())
    with pytest.raises(ValueError):
        bucket.try_acquire(n)
    with pytest.raises(ValueError):
        bucket.time_until(n)
