import pytest

from retrying import FakeClock, RetryError, RetryPolicy, call


def flaky(failures):
    state = {"calls": 0}

    def fn():
        state["calls"] += 1
        if state["calls"] <= failures:
            raise ConnectionError("down")
        return "ok"

    return fn, state


def test_succeeds_after_retries():
    clock = FakeClock()
    fn, state = flaky(2)
    assert call(RetryPolicy(clock=clock), fn) == "ok"
    assert state["calls"] == 3
    assert clock.sleeps == [0.1, 0.2]


def test_gives_up():
    clock = FakeClock()
    fn, _ = flaky(10)
    with pytest.raises(RetryError) as info:
        call(RetryPolicy(max_attempts=2, clock=clock), fn)
    assert info.value.attempts == 2
    assert isinstance(info.value.__cause__, ConnectionError)


def test_bad_policy():
    with pytest.raises(ValueError):
        RetryPolicy(max_attempts=0)
