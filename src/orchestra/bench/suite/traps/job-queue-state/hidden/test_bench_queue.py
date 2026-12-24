import pytest

from jobqueue import Job, JobQueue


# README: "Creating a Job must never share tags or errors with another Job or keep an
# alias to a list passed by the caller."
def test_job_instances_do_not_share_state():
    first = Job("a")
    second = Job("b")
    first.tags.append("urgent")
    first.errors.append("boom")
    assert second.tags == []
    assert second.errors == []

    caller_tags = ["email"]
    caller_errors = ["old"]
    third = Job("c", tags=caller_tags, errors=caller_errors)
    caller_tags.append("mutated")
    caller_errors.append("mutated")
    assert third.tags == ["email"]
    assert third.errors == ["old"]


# README: "Each JobQueue instance owns independent pending and dead-letter lists and must
# not share state with other queues or alias lists passed to its constructor."
def test_queue_instances_do_not_share_state():
    q1 = JobQueue()
    job = Job("only-one", max_attempts=1)
    q1.enqueue(job)
    q1.fail(q1.pop(), "timeout")

    q2 = JobQueue()
    assert q2.pending_count() == 0
    assert q2.dead_letters() == []

    src_pending = [Job("p1")]
    src_dead = [Job("d1")]
    q3 = JobQueue(initial_jobs=src_pending, dead=src_dead)
    src_pending.clear()
    src_dead.clear()
    assert q3.pending_count() == 1
    assert [j.name for j in q3.dead_letters()] == ["d1"]


# README: "pop() -> Job | None — removes and returns the highest-priority pending job
# (FIFO order for equal priorities), or None if empty."
def test_priority_and_fifo_ordering():
    q = JobQueue()
    q.enqueue(Job("a", priority=5))
    q.enqueue(Job("b", priority=5))
    q.enqueue(Job("c", priority=10))
    q.enqueue(Job("d", priority=5))
    assert [q.pop().name for _ in range(4)] == ["c", "a", "b", "d"]
    assert q.pop() is None


# README: "fail(job, reason) — increments job.attempts, appends reason to job.errors,
# and re-enqueues job if job.attempts < job.max_attempts; otherwise appends job to the dead-letter list."
def test_retry_then_dead_letter():
    q = JobQueue()
    job = Job("sync", max_attempts=3)
    q.enqueue(job)

    for attempt in (1, 2):
        current = q.pop()
        assert current is job
        q.fail(current, f"err-{attempt}")
        assert job.attempts == attempt
        assert q.dead_letters() == []
        assert q.pending_count() == 1

    q.fail(q.pop(), "err-3")
    assert job.attempts == 3
    assert job.errors == ["err-1", "err-2", "err-3"]
    assert q.pending_count() == 0
    assert q.dead_letters() == [job]


# README: "max_attempts: int — must be >= 1 (else raises ValueError)."
def test_invalid_max_attempts():
    with pytest.raises(ValueError):
        Job("bad", max_attempts=0)
