from jobsched import JobStatus, ManualClock, Scheduler


def test_basic_dependency_order():
    clock = ManualClock()
    sched = Scheduler(clock, max_concurrent=2)
    sched.submit("a", priority=1)
    sched.submit("b", deps=["a"], priority=10)
    started = sched.start_next()
    assert [j.job_id for j in started] == ["a"]
    sched.complete("a")
    started = sched.start_next()
    assert [j.job_id for j in started] == ["b"]
    sched.complete("b")
    assert sched.get("b").status is JobStatus.SUCCEEDED


def test_priority_selection():
    clock = ManualClock()
    sched = Scheduler(clock, max_concurrent=1)
    sched.submit("low", priority=1)
    sched.submit("high", priority=10)
    started = sched.start_next()
    assert [j.job_id for j in started] == ["high"]
