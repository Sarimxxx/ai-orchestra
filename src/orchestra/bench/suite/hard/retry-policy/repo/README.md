# retrying

Retries a function according to a `RetryPolicy`.

```python
policy = RetryPolicy(max_attempts=5, base=0.2, retry_on=(TimeoutError,))
value = call(policy, fetch, url)            # sync
value = await acall(policy, fetch_async, url)  # async
```

## Rules

1. `call(policy, fn, *args, **kwargs)` calls `fn` and returns its result. Attempts are
   numbered from 1.
2. Only exceptions accepted by `policy.retry_on` are retried. `retry_on` is either a
   tuple of exception classes or a function `exc -> bool`. Any other exception propagates
   at once, unchanged.
3. The delay after failed attempt *n* is `min(max_delay, base * factor ** (n - 1))`. With
   `jitter=True` it is `policy.rng.uniform(0, that)`, so a seeded `random.Random` gives the
   same delays every run.
4. If the exception has a `retry_after` attribute that is a number (seconds), the delay is
   the larger of the computed delay and `retry_after`; `max_delay` does not cap it.
5. Before sleeping, `on_retry(attempt, exc, delay)` is called if the policy has one.
6. `deadline` (seconds, optional) is measured on `policy.clock` from the start of the first
   attempt. No attempt starts after it: if sleeping the delay would end later than the
   deadline, `call` does not sleep and gives up.
7. Giving up (after `max_attempts` attempts or because of the deadline) raises
   `RetryError`; its `attempts` is the number of attempts made and its `__cause__` the
   last exception. `on_retry` is not called for an attempt after which `call` gives up.
8. `acall` follows the same rules for a coroutine function, sleeping with
   `await policy.clock.asleep(delay)`.

`FakeClock` (in `retrying.clock`) records sleeps instead of waiting; tests use it.
