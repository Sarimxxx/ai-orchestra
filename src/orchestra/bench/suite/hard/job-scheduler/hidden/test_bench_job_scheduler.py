import pytest

from jobsched import (
    CycleError,
    JobStatus,
    ManualClock,
    Scheduler,
    SchedulerError,
    UnknownDependencyError,
)


# README.md: "On RUNNING: if attempts <= max_retries (1-based failed attempt number k), status becomes RETRY_WAIT with ready_at = clock.now + retry_delay * (2 ** (k - 1)). Dependents remain PENDING."
def test_exponential_retry_backoff_and_dependents_stay_pending():
    clock = ManualClock(10.0)
    sched = Scheduler(clock)
    sched.submit("a", max_retries=2, retry_delay=5.0)
    sched.submit("b", deps=["a"])

    assert [j.job_id for j in sched.start_next()] == ["a"]
    sched.fail("a", "boom1")
    assert sched.get("a").status is JobStatus.RETRY_WAIT
    assert sched.get("a").ready_at == 15.0  # 10 + 5 * 2^0
    assert sched.get("b").status is JobStatus.PENDING
    assert sched.start_next() == []

    clock.advance(4.9)
    assert sched.start_next() == []
    clock.advance(0.1)
    assert [j.job_id for j in sched.start_next()] == ["a"]
    sched.fail("a", "boom2")
    assert sched.get("a").ready_at == 25.0  # 15 + 5 * 2^1
    assert sched.get("b").status is JobStatus.PENDING


# README.md: "On RUNNING: if attempts > max_retries, status becomes FAILED permanently and all non-terminal transitive dependents become CANCELLED."
def test_permanent_failure_cascades_transitively():
    clock = ManualClock()
    sched = Scheduler(clock)
    sched.submit("a", max_retries=0)
    sched.submit("b", deps=["a"])
    sched.submit("c", deps=["b"])
    sched.start_next()
    sched.fail("a", "fatal")
    assert sched.get("a").status is JobStatus.FAILED
    assert sched.get("b").status is JobStatus.CANCELLED
    assert sched.get("c").status is JobStatus.CANCELLED


# README.md: "Both RUNNING and CANCELLING jobs occupy a concurrency slot and count toward max_concurrent."
def test_cancelling_job_holds_concurrency_slot():
    clock = ManualClock()
    sched = Scheduler(clock, max_concurrent=1)
    sched.submit("a")
    sched.submit("b")
    sched.start_next()
    sched.cancel("a")
    assert sched.get("a").status is JobStatus.CANCELLING
    assert sched.start_next() == []
    sched.complete("a")
    assert sched.get("a").status is JobStatus.CANCELLED
    assert [j.job_id for j in sched.start_next()] == ["b"]


# README.md: "On CANCELLING: no retry is scheduled; status becomes CANCELLED and transitive dependents become CANCELLED."
def test_failing_cancelling_job_does_not_retry_and_cascades():
    clock = ManualClock()
    sched = Scheduler(clock)
    sched.submit("a", max_retries=3, retry_delay=10.0)
    sched.submit("b", deps=["a"])
    sched.submit("c", deps=["b"])
    sched.start_next()
    sched.cancel("a")
    sched.fail("a", "aborted")
    assert sched.get("a").status is JobStatus.CANCELLED
    assert sched.get("b").status is JobStatus.CANCELLED
    assert sched.get("c").status is JobStatus.CANCELLED


# README.md: "Cancelling a terminal job (SUCCEEDED, FAILED, CANCELLED) is an idempotent no-op and never cancels dependents of a SUCCEEDED job."
def test_cancelling_succeeded_job_is_noop():
    clock = ManualClock()
    sched = Scheduler(clock)
    sched.submit("a")
    sched.submit("b", deps=["a"])
    sched.start_next()
    sched.complete("a")
    sched.cancel("a")
    assert sched.get("a").status is JobStatus.SUCCEEDED
    assert sched.get("b").status is JobStatus.PENDING
    assert [j.job_id for j in sched.start_next()] == ["b"]


# README.md: "Cancelling a PENDING or RETRY_WAIT job immediately sets it to CANCELLED and cascades CANCELLED to all non-terminal transitive dependents."
def test_cancel_pending_cascades_transitively():
    clock = ManualClock()
    sched = Scheduler(clock)
    sched.submit("a")
    sched.submit("b", deps=["a"])
    sched.submit("c", deps=["b"])
    sched.cancel("a")
    assert sched.get("a").status is JobStatus.CANCELLED
    assert sched.get("b").status is JobStatus.CANCELLED
    assert sched.get("c").status is JobStatus.CANCELLED


# README.md: "Runnable jobs are selected in order (-priority, ready_at, submitted_seq)."
def test_priority_then_ready_at_then_submitted_seq():
    clock = ManualClock(100.0)
    sched = Scheduler(clock, max_concurrent=10)
    sched.submit("late", priority=5, ready_at=50.0)
    sched.submit("early2", priority=5, ready_at=10.0)
    sched.submit("early1", priority=5, ready_at=10.0)
    sched.submit("urgent", priority=10, ready_at=99.0)
    started = sched.start_next()
    assert [j.job_id for j in started] == ["urgent", "early2", "early1", "late"]


# README.md: "A job is runnable iff its status is PENDING or RETRY_WAIT, ready_at <= clock.now, and every job in deps has status SUCCEEDED."
def test_future_ready_at_waits_for_clock():
    clock = ManualClock(0.0)
    sched = Scheduler(clock)
    sched.submit("later", ready_at=20.0)
    assert sched.start_next() == []
    clock.advance(20.0)
    assert [j.job_id for j in sched.start_next()] == ["later"]


# README.md: "On any error in submit, scheduler state must remain unchanged."
def test_invalid_submit_is_atomic():
    clock = ManualClock()
    sched = Scheduler(clock)
    sched.submit("a")
    with pytest.raises(UnknownDependencyError):
        sched.submit("bad", deps=["missing"])
    with pytest.raises(CycleError):
        sched.submit("self", deps=["self"])
    with pytest.raises(SchedulerError):
        sched.get("bad")
    with pytest.raises(SchedulerError):
        sched.get("self")
