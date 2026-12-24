from jobqueue import Job, JobQueue


def test_fail_moves_job_to_dead_letters(sample_queue: JobQueue):
    job = sample_queue.pop()
    assert job is not None
    sample_queue.fail(job, "smtp timeout")
    assert sample_queue.pending_count() == 0
    assert [j.name for j in sample_queue.dead_letters()] == ["send-welcome"]


def test_fresh_sample_queue_is_clean(sample_queue: JobQueue):
    assert sample_queue.pending_count() == 1
    assert sample_queue.dead_letters() == []
    job = sample_queue.pop()
    assert job is not None
    assert job.name == "send-welcome"
    assert job.errors == []
    assert job.tags == []


def test_priority_ordering():
    queue = JobQueue(initial_jobs=[])
    queue.enqueue(Job("low", priority=1, tags=[], errors=[]))
    queue.enqueue(Job("high", priority=10, tags=[], errors=[]))
    queue.enqueue(Job("mid", priority=5, tags=[], errors=[]))
    assert [queue.pop().name for _ in range(3)] == ["high", "mid", "low"]
