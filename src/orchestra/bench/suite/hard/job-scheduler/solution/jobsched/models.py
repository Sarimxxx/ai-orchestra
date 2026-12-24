"""Job model and status enum."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class JobStatus(Enum):
    """Lifecycle states of a scheduled job."""

    PENDING = "pending"
    RETRY_WAIT = "retry_wait"
    RUNNING = "running"
    CANCELLING = "cancelling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATUSES = frozenset(
    {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}
)


@dataclass
class Job:
    """Mutable job state tracked by the scheduler."""

    job_id: str
    priority: int
    deps: tuple[str, ...]
    max_retries: int
    retry_delay: float
    ready_at: float
    submitted_seq: int
    status: JobStatus = JobStatus.PENDING
    attempts: int = 0
    last_error: str = ""

    def is_runnable(self, now: float) -> bool:
        """Check whether the job status and ``ready_at`` permit starting at ``now``."""
        return (
            self.status in (JobStatus.PENDING, JobStatus.RETRY_WAIT)
            and self.ready_at <= now
        )
