"""Priority job queue with dead-letter handling (README.md, "JobQueue")."""

from __future__ import annotations

from collections.abc import Iterable

from jobqueue.models import Job


class JobQueue:
    """In-memory priority queue with FIFO tie-breaking and dead-letter storage."""

    def __init__(
        self,
        initial_jobs: Iterable[Job] | None = None,
        dead: Iterable[Job] | None = None,
    ) -> None:
        self._pending = list(initial_jobs) if initial_jobs is not None else []
        self._dead = list(dead) if dead is not None else []
        self._seq = 0

    def enqueue(self, job: Job) -> None:
        self._pending.append(job)
        self._seq += 1

    def enqueue_all(self, jobs: Iterable[Job]) -> None:
        for job in jobs:
            self.enqueue(job)

    def _best_index(self) -> int | None:
        if not self._pending:
            return None
        best_idx = 0
        for idx in range(1, len(self._pending)):
            if self._pending[idx].priority > self._pending[best_idx].priority:
                best_idx = idx
        return best_idx

    def peek(self) -> Job | None:
        best_idx = self._best_index()
        if best_idx is None:
            return None
        return self._pending[best_idx]

    def pop(self) -> Job | None:
        best_idx = self._best_index()
        if best_idx is None:
            return None
        return self._pending.pop(best_idx)

    def fail(self, job: Job, reason: str) -> None:
        job.attempts += 1
        job.errors.append(reason)
        if job.attempts < job.max_attempts:
            self.enqueue(job)
        else:
            self._dead.append(job)

    def pending_count(self) -> int:
        return len(self._pending)

    def dead_letters(self) -> list[Job]:
        return list(self._dead)
