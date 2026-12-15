import asyncio
import random

import pytest

from retrying import FakeClock, RetryError, RetryPolicy, acall, call


class Busy(Exception):
    def __init__(self, retry_after=None):
        super().__init__("busy")
        self.retry_after = retry_after


def failing(*errors, result="ok"):
    queue = list(errors)
    calls = []

    def fn(*args, **kwargs):
        calls.append((args, kwargs))
        if queue:
            raise queue.pop(0)
        return result

    return fn, calls


def test_arguments_and_result():
    fn, calls = failing(ConnectionError())
    assert call(RetryPolicy(clock=FakeClock()), fn, 1, key="v") == "ok"
    assert calls == [((1,), {"key": "v"})] * 2


def test_only_accepted_exceptions_are_retried():
    error = ValueError("bad input")
    fn, calls = failing(error)
    with pytest.raises(ValueError) as info:
        call(RetryPolicy(retry_on=(ConnectionError,), clock=FakeClock()), fn)
    assert info.value is error
    assert len(calls) == 1


def test_retry_on_predicate():
    clock = FakeClock()
    fn, calls = failing(Busy(), Busy(), KeyError("x"))
    policy = RetryPolicy(max_attempts=5, retry_on=lambda e: isinstance(e, Busy), clock=clock)
    with pytest.raises(KeyError):
        call(policy, fn)
    assert len(calls) == 3
    assert clock.sleeps == [0.1, 0.2]


def test_exponential_delays_are_capped():
    clock = FakeClock()
    fn, _ = failing(*[ConnectionError()] * 4)
    policy = RetryPolicy(max_attempts=5, base=1, factor=3, max_delay=5, clock=clock)
    assert call(policy, fn) == "ok"
    assert clock.sleeps == [1, 3, 5, 5]


def test_jitter_uses_the_policy_rng():
    clock = FakeClock()
    fn, _ = failing(*[ConnectionError()] * 3)
    policy = RetryPolicy(
        max_attempts=4, base=1, factor=2, jitter=True, rng=random.Random(7), clock=clock
    )
    call(policy, fn)
    replay = random.Random(7)
    assert clock.sleeps == [replay.uniform(0, 1), replay.uniform(0, 2), replay.uniform(0, 4)]


def test_retry_after_raises_the_delay_and_ignores_the_cap():
    clock = FakeClock()
    fn, _ = failing(Busy(7), Busy(0.05), Busy("soon"), Busy(None))
    policy = RetryPolicy(max_attempts=5, base=1, factor=1, max_delay=2, clock=clock)
    call(policy, fn)
    assert clock.sleeps == [7, 1, 1, 1]


def test_on_retry_is_not_called_when_giving_up():
    seen = []
    clock = FakeClock()
    fn, _ = failing(*[ConnectionError()] * 5)
    policy = RetryPolicy(
        max_attempts=3, base=1, clock=clock, on_retry=lambda a, e, d: seen.append((a, type(e), d))
    )
    with pytest.raises(RetryError) as info:
        call(policy, fn)
    assert info.value.attempts == 3
    assert seen == [(1, ConnectionError, 1), (2, ConnectionError, 2)]


def test_deadline_stops_before_an_attempt_would_start_late():
    clock = FakeClock()
    fn, calls = failing(*[ConnectionError()] * 10)
    policy = RetryPolicy(max_attempts=10, base=1, factor=2, deadline=4, clock=clock)
    with pytest.raises(RetryError) as info:
        call(policy, fn)
    # t=0 fail, sleep 1; t=1 fail, sleep 2 (ends at 3 <= 4); t=3 fail, 4 more would end at 7.
    assert clock.sleeps == [1, 2]
    assert info.value.attempts == 3
    assert len(calls) == 3
    assert isinstance(info.value.__cause__, ConnectionError)


def test_deadline_counts_time_spent_in_attempts():
    clock = FakeClock()

    def slow():
        clock.advance(3)
        raise ConnectionError()

    with pytest.raises(RetryError) as info:
        call(RetryPolicy(max_attempts=10, base=1, deadline=5, clock=clock), slow)
    assert info.value.attempts == 2  # 0-3 first, sleep 1, 4-7 second: 7 + 2 > 5
    assert clock.sleeps == [1]


def test_deadline_boundary_is_inclusive():
    clock = FakeClock()
    fn, calls = failing(ConnectionError(), ConnectionError())
    policy = RetryPolicy(max_attempts=5, base=1, factor=2, deadline=3, clock=clock)
    assert call(policy, fn) == "ok"
    assert clock.sleeps == [1, 2]


def afailing(*errors):
    fn, calls = failing(*errors)

    async def coro(*args, **kwargs):
        await asyncio.sleep(0)
        return fn(*args, **kwargs)

    return coro, calls


def test_acall_retries_with_the_same_rules():
    clock = FakeClock()
    coro, calls = afailing(Busy(3), ConnectionError())
    policy = RetryPolicy(max_attempts=4, base=1, clock=clock)
    assert asyncio.run(acall(policy, coro, "x")) == "ok"
    assert clock.sleeps == [3, 2]
    assert calls == [(("x",), {})] * 3


def test_acall_gives_up_and_propagates():
    clock = FakeClock()
    coro, _ = afailing(*[ConnectionError()] * 5)
    with pytest.raises(RetryError) as info:
        asyncio.run(acall(RetryPolicy(max_attempts=2, clock=clock), coro))
    assert info.value.attempts == 2
    coro, calls = afailing(TypeError("no"))
    with pytest.raises(TypeError):
        asyncio.run(acall(RetryPolicy(retry_on=(OSError,), clock=clock), coro))
    assert len(calls) == 1
