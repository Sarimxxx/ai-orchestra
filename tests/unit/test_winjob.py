from __future__ import annotations

import subprocess
import sys

import pytest

from tests.support import wait_until_dead

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Objects")


def spawn_suspended(code: str = "import time; time.sleep(60)") -> subprocess.Popen[bytes]:
    from orchestra.core import winjob

    return subprocess.Popen(
        [sys.executable, "-c", code],
        creationflags=winjob.CREATE_SUSPENDED | winjob.CREATE_NO_WINDOW,
    )


def test_assign_resume_and_terminate() -> None:
    from orchestra.core import winjob

    process = spawn_suspended()
    with winjob.JobObject() as job:
        job.assign(process.pid)
        winjob.resume_process(process.pid)
        assert winjob.pid_alive(process.pid)
        assert job.active_processes() >= 1
        job.terminate()
        process.wait(timeout=10)
        assert wait_until_dead(process.pid)
    assert job.closed


def test_closing_the_job_kills_its_processes() -> None:
    from orchestra.core import winjob

    process = spawn_suspended()
    job = winjob.JobObject()
    job.assign(process.pid)
    winjob.resume_process(process.pid)
    job.close()
    process.wait(timeout=10)
    assert not winjob.pid_alive(process.pid)
    job.terminate()  # no-op on a closed job
    job.close()  # idempotent


def test_closed_job_refuses_work() -> None:
    from orchestra.core import winjob

    job = winjob.JobObject()
    job.close()
    with pytest.raises(ValueError, match="closed"):
        job.assign(1)


def test_resume_does_not_walk_every_thread_of_the_machine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The system-wide snapshot cost about 50 ms for each process we start."""
    from orchestra.core import winjob

    def snapshot(*_args: object) -> int:
        raise AssertionError("took a system-wide thread snapshot")

    monkeypatch.setattr(winjob, "_CreateToolhelp32Snapshot", snapshot)
    process = spawn_suspended("raise SystemExit(7)")
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=0.5)  # still suspended
        winjob.resume_process(process.pid)
        assert process.wait(timeout=30) == 7
    finally:
        process.kill()


@pytest.mark.parametrize("native", [None, lambda _handle: -1], ids=["missing", "refused"])
def test_resume_falls_back_to_the_documented_way(
    monkeypatch: pytest.MonkeyPatch, native: object
) -> None:
    from orchestra.core import winjob

    monkeypatch.setattr(winjob, "_NtResumeProcess", native)
    process = spawn_suspended("raise SystemExit(7)")
    try:
        winjob.resume_process(process.pid)
        assert process.wait(timeout=30) == 7
    finally:
        process.kill()


def test_resume_unknown_process_fails() -> None:
    from orchestra.core import winjob

    with pytest.raises(OSError, match="resumed"):
        winjob.resume_process(0x7FFF_FFF0)


def test_terminate_pid_and_pid_alive() -> None:
    from orchestra.core import winjob

    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert winjob.pid_alive(process.pid)
        assert winjob.terminate_pid(process.pid)
        process.wait(timeout=10)
        assert not winjob.pid_alive(process.pid)
    finally:
        process.kill()
    assert not winjob.terminate_pid(0x7FFF_FFF0)
