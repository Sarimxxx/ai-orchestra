# jobsched

In-memory DAG job scheduler with priorities, exponential retries, cancellation,
and a manual clock.

## Public API

Exported from `jobsched`:

- Exceptions: `SchedulerError(ValueError)`, `UnknownDependencyError(SchedulerError)`, `CycleError(SchedulerError)`.
- Types: `ManualClock(start=0.0)` (`.now`, `.advance(seconds)`), `JobStatus` (`PENDING`, `RETRY_WAIT`, `RUNNING`, `CANCELLING`, `SUCCEEDED`, `FAILED`, `CANCELLED`), `Job`.
- Scheduler: `Scheduler(clock: ManualClock, max_concurrent: int = 1)`:
  - `submit(job_id: str, *, priority: int = 0, deps: Sequence[str] = (), max_retries: int = 0, retry_delay: float = 0.0, ready_at: float | None = None) -> Job`
  - `start_next() -> list[Job]`
  - `complete(job_id: str) -> None`
  - `fail(job_id: str, error: str = "") -> None`
  - `cancel(job_id: str) -> None`
  - `get(job_id: str) -> Job`

## Rules

1. **Validation and atomicity.**
   - `max_concurrent` must be positive (`>= 1`); `max_retries < 0` or `retry_delay < 0` or duplicate `job_id` raise `SchedulerError`.
   - Every dependency ID in `deps` must already exist (`UnknownDependencyError`); self-dependency or any cycle raises `CycleError`.
   - On any error in `submit`, scheduler state must remain unchanged.
   - `ready_at` defaults to `clock.now` when `None`.
2. **Runnable jobs and ordering.**
   - A job is runnable iff its status is `PENDING` or `RETRY_WAIT`, `ready_at <= clock.now`, and every job in `deps` has status `SUCCEEDED`.
   - Runnable jobs are selected in order `(-priority, ready_at, submitted_seq)`.
   - `start_next()` transitions runnable jobs to `RUNNING` (incrementing `attempts` by 1) until active jobs reach `max_concurrent`, and returns the list of newly started `Job` objects in start order.
3. **Concurrency limit.** Both `RUNNING` and `CANCELLING` jobs occupy a concurrency slot and count toward `max_concurrent`.
4. **Completion and retries.**
   - `complete(job_id)` is valid only for `RUNNING` or `CANCELLING` jobs (`SchedulerError` otherwise).
     - On `RUNNING`: status becomes `SUCCEEDED`.
     - On `CANCELLING`: status becomes `CANCELLED` (and transitive dependents become `CANCELLED` if not already terminal).
   - `fail(job_id, error="")` is valid only for `RUNNING` or `CANCELLING` jobs (`SchedulerError` otherwise).
     - Records `last_error = error`.
     - On `CANCELLING`: no retry is scheduled; status becomes `CANCELLED` and transitive dependents become `CANCELLED`.
     - On `RUNNING`: if `attempts <= max_retries` (1-based failed attempt number `k`), status becomes `RETRY_WAIT` with `ready_at = clock.now + retry_delay * (2 ** (k - 1))`. Dependents remain `PENDING`.
     - On `RUNNING`: if `attempts > max_retries`, status becomes `FAILED` permanently and all non-terminal **transitive** dependents become `CANCELLED`.
5. **Cancellation.**
   - Unknown `job_id` raises `SchedulerError`.
   - Cancelling a `PENDING` or `RETRY_WAIT` job immediately sets it to `CANCELLED` and cascades `CANCELLED` to all non-terminal **transitive** dependents.
   - Cancelling a `RUNNING` job sets it to `CANCELLING` (it keeps occupying its concurrency slot until `complete()` or `fail()` is called). Its transitive dependents are cancelled when the job transitions to `CANCELLED` in `complete()` or `fail()`.
   - Cancelling a `CANCELLING` job is an idempotent no-op.
   - Cancelling a terminal job (`SUCCEEDED`, `FAILED`, `CANCELLED`) is an idempotent no-op and **never** cancels dependents of a `SUCCEEDED` job.
   - Cascading never overwrites an already terminal job (`SUCCEEDED`, `FAILED`, `CANCELLED`). If a cascaded dependent is currently `RUNNING`, it moves to `CANCELLING`.
