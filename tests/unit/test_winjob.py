from __future__ import annotations

import subprocess
import sys

import pytest

from tests.support import wait_until_dead

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Objects")


def spawn_suspended() -> subprocess.Popen[bytes]:
    from orchestra.core import winjob

    return subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        creationflags=winjob.CREATE_SUSPENDED | winjob.CREATE_NO_WINDOW,
    )


def test_assign_resume_and_terminate() -> None:
    from orchestra.core import winjob

    process = spawn_suspended()
    with winjob.JobObject() as job:
        job.assign(process.pid)
        assert winjob.resume_process(process.pid) >= 1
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
