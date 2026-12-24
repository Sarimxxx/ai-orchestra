import pytest

from jobqueue import Job, JobQueue


@pytest.fixture
def sample_queue() -> JobQueue:
    queue = JobQueue(initial_jobs=[], dead=[])
    queue.enqueue(Job("send-welcome", priority=1, max_attempts=1, tags=[], errors=[]))
    return queue
