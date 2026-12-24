"""DAG job scheduler implementation."""

from __future__ import annotations

from collections.abc import Sequence

from jobsched.clock import ManualClock
from jobsched.errors import CycleError, SchedulerError, UnknownDependencyError
from jobsched.graph import all_downstream, would_create_cycle
from jobsched.models import TERMINAL_STATUSES, Job, JobStatus


class Scheduler:
    """Schedules jobs respecting dependencies, priorities, retries, and cancellation."""

    def __init__(self, clock: ManualClock, max_concurrent: int = 1) -> None:
        if isinstance(max_concurrent, bool) or not isinstance(max_concurrent, int) or max_concurrent < 1:
            raise SchedulerError("max_concurrent must be at least 1")
        self._clock = clock
        self._max_concurrent = max_concurrent
        self._seq = 0
        self._jobs: dict[str, Job] = {}
        self._children: dict[str, set[str]] = {}

    def get(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if job is None:
            raise SchedulerError(f"unknown job: {job_id!r}")
        return job

    def submit(
        self,
        job_id: str,
        *,
        priority: int = 0,
        deps: Sequence[str] = (),
        max_retries: int = 0,
        retry_delay: float = 0.0,
        ready_at: float | None = None,
    ) -> Job:
        if job_id in self._jobs:
            raise SchedulerError(f"duplicate job_id: {job_id!r}")
        if max_retries < 0 or retry_delay < 0:
            raise SchedulerError("max_retries and retry_delay must be non-negative")
        dep_tuple = tuple(dict.fromkeys(deps))
        for dep in dep_tuple:
            if dep == job_id:
                raise CycleError(f"self-dependency on {job_id!r}")
            if dep not in self._jobs:
                raise UnknownDependencyError(f"unknown dependency: {dep!r}")
        if would_create_cycle(job_id, dep_tuple, self._children):
            raise CycleError(f"cycle detected involving {job_id!r}")

        self._seq += 1
        job = Job(
            job_id=job_id,
            priority=priority,
            deps=dep_tuple,
            max_retries=max_retries,
            retry_delay=float(retry_delay),
            ready_at=self._clock.now if ready_at is None else float(ready_at),
            submitted_seq=self._seq,
        )
        self._jobs[job_id] = job
        self._children.setdefault(job_id, set())
        for dep in dep_tuple:
            self._children.setdefault(dep, set()).add(job_id)
        return job

    def _active_count(self) -> int:
        return sum(
            1
            for j in self._jobs.values()
            if j.status in (JobStatus.RUNNING, JobStatus.CANCELLING)
        )

    def _deps_succeeded(self, job: Job) -> bool:
        return all(self._jobs[d].status is JobStatus.SUCCEEDED for d in job.deps)

    def start_next(self) -> list[Job]:
        slots = self._max_concurrent - self._active_count()
        if slots <= 0:
            return []
        runnable = [
            j
            for j in self._jobs.values()
            if j.is_runnable(self._clock.now) and self._deps_succeeded(j)
        ]
        runnable.sort(key=lambda j: (-j.priority, j.ready_at, j.submitted_seq))
        started: list[Job] = []
        for job in runnable[:slots]:
            job.status = JobStatus.RUNNING
            job.attempts += 1
            started.append(job)
        return started

    def _cascade_cancel(self, job_id: str) -> None:
        for dep_id in all_downstream(job_id, self._children):
            dep = self._jobs[dep_id]
            if dep.status in TERMINAL_STATUSES:
                continue
            if dep.status is JobStatus.RUNNING:
                dep.status = JobStatus.CANCELLING
            elif dep.status is JobStatus.CANCELLING:
                continue
            else:
                dep.status = JobStatus.CANCELLED

    def complete(self, job_id: str) -> None:
        job = self.get(job_id)
        if job.status not in (JobStatus.RUNNING, JobStatus.CANCELLING):
            raise SchedulerError(f"job {job_id!r} is not running")
        if job.status is JobStatus.CANCELLING:
            job.status = JobStatus.CANCELLED
            self._cascade_cancel(job_id)
        else:
            job.status = JobStatus.SUCCEEDED

    def fail(self, job_id: str, error: str = "") -> None:
        job = self.get(job_id)
        if job.status not in (JobStatus.RUNNING, JobStatus.CANCELLING):
            raise SchedulerError(f"job {job_id!r} is not running")
        job.last_error = error
        if job.status is JobStatus.CANCELLING:
            job.status = JobStatus.CANCELLED
            self._cascade_cancel(job_id)
            return
        if job.attempts <= job.max_retries:
            job.status = JobStatus.RETRY_WAIT
            job.ready_at = self._clock.now + job.retry_delay * (2 ** (job.attempts - 1))
        else:
            job.status = JobStatus.FAILED
            self._cascade_cancel(job_id)

    def cancel(self, job_id: str) -> None:
        job = self.get(job_id)
        if job.status in TERMINAL_STATUSES or job.status is JobStatus.CANCELLING:
            return
        if job.status is JobStatus.RUNNING:
            job.status = JobStatus.CANCELLING
            return
        job.status = JobStatus.CANCELLED
        self._cascade_cancel(job_id)
