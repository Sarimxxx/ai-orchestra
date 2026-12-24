# jobqueue

In-memory priority job queue with retry tracking and a dead-letter list.

## Job

`Job(name, priority=0, max_attempts=3, tags=None, errors=None)`:

* `name: str` — job identifier.
* `priority: int` — higher values run first.
* `max_attempts: int` — must be `>= 1` (else raises `ValueError`).
* `tags: list[str]` — per-job copy of tags (empty list if omitted).
* `errors: list[str]` — per-job failure reasons (empty list if omitted).
* `attempts: int` — starts at `0`, incremented each time `fail` is called on the job.

Creating a `Job` must never share `tags` or `errors` with another `Job` or keep an
alias to a list passed by the caller.

## JobQueue

`JobQueue(initial_jobs=None, dead=None)`:

* `enqueue(job)` — adds `job` to the pending queue.
* `pop() -> Job | None` — removes and returns the highest-priority pending job (FIFO
  order for equal priorities), or `None` if empty.
* `fail(job, reason)` — increments `job.attempts`, appends `reason` to `job.errors`,
  and re-enqueues `job` if `job.attempts < job.max_attempts`; otherwise appends `job`
  to the dead-letter list.
* `pending_count() -> int` — number of waiting jobs.
* `dead_letters() -> list[Job]` — returns a copy of the dead-letter list.

Each `JobQueue` instance owns independent pending and dead-letter lists and must not
share state with other queues or alias lists passed to its constructor.
