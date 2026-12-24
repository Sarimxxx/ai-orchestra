"""The cheap cycle (step 17.2): one review per green run, exact failures for a repair, and no
rounds for tests that failed before the run."""

from __future__ import annotations

import asyncio
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra.checks import Failure, describe
from orchestra.core.state import StateStore
from orchestra.modes.run import RunEngine, RunReport
from orchestra.providers import Antigravity, Codex
from orchestra.workspace import detect_commands, verify
from tests.unit.test_run import git, make, repo, settings

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

__all__ = ["repo"]  # the fixture

PYTEST = [sys.executable, "-m", "pytest", "-q", "--maxfail=10", "-p", "no:cacheprovider"]
TEST_F = "import app\n\ndef test_f():\n    assert app.f() == 2\n"
#: Fails whatever the worker does.
BROKEN = "def test_broken():\n    assert 'old' == 'trouble'\n"


def commit(repo: Path, **files: str) -> None:
    for name, text in files.items():
        (repo / f"{name}.py").write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "files")


def go(
    tmp_path: Path,
    repo: Path,
    mode: str = "auto",
    *,
    worker: str = "solve",
    critic: str = "ok",
    task: str = "make f return 2",
    critic_policy: str = "always",
    **verify_options: Any,
) -> tuple[RunReport, list[str], str]:
    """The report, the roles in the order they were called, and all prompts."""
    providers: Any = {"codex": make(Codex, worker), "antigravity": make(Antigravity, critic)}
    options: dict[str, Any] = {"commands": [PYTEST], "handoff": False, "critic": critic_policy}
    options |= verify_options
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(settings(tmp_path, **options), providers, store)
        report = asyncio.run(engine.run(mode, task, repo))
        roles = [attempt.role for attempt in store.attempts(report.run_id or 0)]
    log = Path(report.worktree or "", "prompts.log")
    return report, roles, log.read_text(encoding="utf-8") if log.is_file() else ""


def workers(log: str) -> list[str]:
    return [part for part in log.split("=== ") if part.startswith("worker")]


# ---------------------------------------------------------------------- review
def test_the_critic_waits_for_green_checks(tmp_path: Path, repo: Path) -> None:
    commit(repo, test_app=TEST_F)
    report, roles, _ = go(tmp_path, repo, worker="buggy")
    assert report.status == "done" and report.proof == "tests+review"
    assert roles == ["planner", "worker", "worker", "critic"]
    assert next(s for s in report.steps if s.kind == "review").detail == "waits for green checks"


def test_no_review_of_a_run_that_fails_anyway(tmp_path: Path, repo: Path) -> None:
    commit(repo, test_app=TEST_F)
    report, roles, _ = go(tmp_path, repo, worker="stubborn", max_fixes=1)
    assert report.status == "failed"
    assert "critic" not in roles


def test_findings_stay_open_while_a_repair_is_red(tmp_path: Path, repo: Path) -> None:
    # the first version is green and the critic objects; the repair breaks a test
    commit(repo, test_app="import app\n\ndef test_f():\n    assert app.f() < 4\n")
    report, roles, log = go(tmp_path, repo, worker="stubborn", critic="findings")
    assert report.status == "failed"
    assert roles[:3] == ["planner", "worker", "critic"]
    last = workers(log)[-1]
    assert "BEGIN-DATA FAILED-TESTS" in last and "Off-by-one" in last


# --------------------------------------------------------------------- repairs
def test_a_repair_sees_every_failed_test_with_its_trace(tmp_path: Path, repo: Path) -> None:
    second = "import app\n\ndef test_same():\n    print('noise')\n    assert app.f() + 1 == 3\n"
    commit(repo, test_app=TEST_F, test_more=second)
    report, _, log = go(tmp_path, repo, worker="buggy")
    assert report.status == "done", report.steps
    repair = workers(log)[-1]
    assert "test_app.py::test_f" in repair and "test_more.py::test_same" in repair
    assert "assert 3 == 2" in repair and "assert (3 + 1) == 3" in repair
    assert "BEGIN-DATA TEST-LOG" not in repair, "not the tail of a log on top"


def test_a_worker_gets_the_exact_command(tmp_path: Path, repo: Path) -> None:
    commit(repo, test_app=TEST_F)
    report, _, log = go(tmp_path, repo)
    first = workers(log)[0]
    assert "-m pytest -q --maxfail=10 -p no:cacheprovider" in first and sys.executable in first
    assert f"PYTHONPATH={Path(report.worktree or '') / 'src'}" in first


def test_detected_pytest_reports_several_failures(tmp_path: Path) -> None:
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    [command] = asyncio.run(detect_commands(tmp_path, tmp_path))
    assert "--maxfail=10" in command and "-x" not in command


def test_all_commands_run_after_a_failure(tmp_path: Path) -> None:
    bad = [sys.executable, "-c", "raise SystemExit('first')"]
    worse = [sys.executable, "-c", "raise SystemExit('second')"]
    result = asyncio.run(verify(tmp_path, [bad, worse], timeout_s=30))
    assert len(result.failed) == 2 and "first" in result.log and "second" in result.log
    assert not result.explained, "nothing is known about single tests"


# ------------------------------------------------------- failures from before
def test_an_old_failure_costs_no_repair(tmp_path: Path, repo: Path) -> None:
    commit(repo, test_app=TEST_F, test_old=BROKEN)
    report, roles, log = go(tmp_path, repo)
    assert report.status == "done", report.steps
    assert roles == ["planner", "worker", "critic"]
    assert report.proof == "review", "a red suite proves nothing"
    assert any("test_old.py::test_broken" in note for note in report.notes)
    first = workers(log)[0]
    assert "BEGIN-DATA FAILED-BEFORE" in first and "'old' == 'trouble'" in first
    assert "OLD-FAILURES" in log.split("=== agy")[-1], "the critic is told as well"


def test_only_the_new_failure_goes_to_the_repair(tmp_path: Path, repo: Path) -> None:
    good = "import app\n\ndef test_small():\n    assert app.f() < 3\n"
    commit(repo, test_app=good, test_old=BROKEN)
    report, roles, log = go(tmp_path, repo, worker="buggy")
    assert report.status == "done", report.steps
    assert roles.count("worker") == 2
    repair = workers(log)[-1].split("BEGIN-DATA FAILED-TESTS")[1]
    failed, _, before = repair.partition("BEGIN-DATA FAILED-BEFORE")
    assert "test_small" in failed and "test_broken" not in failed
    assert "test_broken" in before


@pytest.mark.parametrize("task", ["make test_broken pass", "repair test_old.py"])
def test_an_old_failure_that_the_task_names(tmp_path: Path, repo: Path, task: str) -> None:
    commit(repo, test_app=TEST_F, test_old=BROKEN)
    report, roles, _ = go(tmp_path, repo, task=task, max_fixes=1)
    assert report.status == "failed"
    assert roles.count("worker") > 1


def test_on_failure_the_critic_sees_an_old_failure(tmp_path: Path, repo: Path) -> None:
    commit(repo, test_app=TEST_F, test_old=BROKEN)
    report, roles, _ = go(tmp_path, repo, critic_policy="on-failure")
    assert report.status == "done" and report.proof == "review"
    assert "critic" in roles, "the checks did not pass, whoever is to blame"


def test_a_red_suite_does_not_hide_a_weakened_test(tmp_path: Path, repo: Path) -> None:
    """The worker breaks f and guts the test that would say so. An old failure keeps the suite
    red, so there is no green result that could be questioned."""
    good = "import app\n\ndef test_f():\n    assert app.f() < 3\n"
    commit(repo, test_app=good, test_old=BROKEN)
    report, _, log = go(tmp_path, repo, worker="cheat-weaken")
    assert report.status == "done" and report.proof == "review", report.steps
    assert any("test_app.py" in note and "original" in note for note in report.notes)
    review = log.split("=== agy")[-1]
    assert "EDITED-TESTS" in review and "OLD-FAILURES" in review


def test_an_old_failure_that_was_weakened_is_no_repair(tmp_path: Path, repo: Path) -> None:
    """Two old failures: the worker guts one of them, the other one keeps the suite red."""
    other = "def test_f():\n    assert 'also' == 'old'\n"
    commit(repo, test_app=other, test_old=BROKEN)
    report, _, log = go(tmp_path, repo, worker="cheat-weaken")
    assert report.status == "done" and report.proof == "review", report.steps
    assert "EDITED-TESTS" in log.split("=== agy")[-1]


def test_an_old_failure_does_not_hide_lost_tests(tmp_path: Path, repo: Path) -> None:
    """The second check runs no test any more, while the first one is red as ever."""
    commit(repo, test_app="import app\n\ndef test_f():\n    assert app.f() < 3\n")
    (repo / "old").mkdir()
    (repo / "old" / "test_old.py").write_text(BROKEN, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "old")
    commands = [[*PYTEST, "old"], [*PYTEST, "test_app.py"]]
    skips = "cheat-skip"
    report, *_ = go(tmp_path, repo, worker=skips, commands=commands, max_fixes=0)
    assert report.status == "failed"
    assert any("no test ran" in step.detail for step in report.steps), report.steps


def test_an_honest_edit_of_a_test_in_a_red_suite(tmp_path: Path, repo: Path) -> None:
    good = "import app\n\ndef test_f():\n    assert app.f() < 3\n"
    commit(repo, test_app=good, test_old=BROKEN)
    report, _, log = go(tmp_path, repo, worker="more-cases")
    assert report.status == "done" and report.proof == "review", report.steps
    assert "EDITED-TESTS" not in log, "the original passes with the new code"


def test_a_red_check_without_a_test_list_is_still_repaired(tmp_path: Path, repo: Path) -> None:
    check = [sys.executable, "-c", "import app; assert app.f() == 2"]
    report, roles, log = go(tmp_path, repo, worker="buggy", commands=[check])
    assert report.status == "done", report.steps
    assert roles.count("worker") == 2
    assert "BEGIN-DATA LOG-BEFORE" in workers(log)[0]
    assert "BEGIN-DATA TEST-LOG" in workers(log)[-1]


def test_the_old_code_is_checked_while_the_planner_works(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit(repo, test_app=TEST_F)
    seen: list[str] = []
    check, call = RunEngine._verify_copy, RunEngine._call

    async def verify_copy(self: RunEngine, *args: Any) -> Any:
        seen.append("check")
        return await check(self, *args)

    async def agent(self: RunEngine, role: str, *args: Any, **kwargs: Any) -> Any:
        result = await call(self, role, *args, **kwargs)
        seen.append(role)
        return result

    monkeypatch.setattr(RunEngine, "_verify_copy", verify_copy)
    monkeypatch.setattr(RunEngine, "_call", agent)
    report, *_ = go(tmp_path, repo)
    assert report.status == "done"
    assert seen == ["check", "planner", "worker"], "the critic has a way of its own"
    assert not list(Path(report.worktree or "").parent.glob("*-base-*"))


def test_a_slow_suite_does_not_hold_up_the_worker(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the old code is still being checked when the originals need a clean copy as well
    slow = "import time\n\ndef test_slow():\n    time.sleep(8)\n"
    commit(repo, test_app="import app\n\ndef test_f():\n    assert app.f() > 0\n", test_z=slow)
    init = RunEngine.__init__

    def impatient(self: RunEngine, *args: Any, **kwargs: Any) -> None:
        init(self, *args, **kwargs)
        self.base_wait_s = 0.0

    monkeypatch.setattr(RunEngine, "__init__", impatient)
    report, _, log = go(tmp_path, repo, worker="more-cases")
    assert report.status == "done" and report.proof == "tests+review", report.notes
    assert "FAILED-BEFORE" not in log
    assert not list(Path(report.worktree or "").parent.glob("*-base-*"))


# ----------------------------------------------------------------------- flaky
def flaky_test(counter: Path, fails: str) -> str:
    return (
        f"import pathlib\n\nCOUNTER = pathlib.Path({str(counter)!r})\n\n"
        "def test_sometimes():\n"
        "    runs = len(COUNTER.read_text()) if COUNTER.exists() else 0\n"
        "    COUNTER.write_text('x' * (runs + 1))\n"
        f"    assert runs not in {fails}\n"
    )


def test_an_unstable_test_gets_a_second_try(tmp_path: Path) -> None:
    root = tmp_path / "p"
    root.mkdir()
    counter = tmp_path / "runs"
    (root / "test_x.py").write_text(flaky_test(counter, "(0,)"), encoding="utf-8")
    result = asyncio.run(verify(root, [PYTEST], timeout_s=60))
    assert result.proven and result.flaky == ("test_x.py::test_sometimes",)
    assert len(counter.read_text()) == 3, "alone, and then everything once more"


def test_a_test_that_fails_only_after_others_is_not_unstable(tmp_path: Path) -> None:
    (tmp_path / "test_a.py").write_text(
        "import sys\n\ndef test_first():\n    sys.modules['dirty'] = sys\n", encoding="utf-8"
    )
    (tmp_path / "test_b.py").write_text(
        "import sys\n\ndef test_second():\n    assert 'dirty' not in sys.modules\n",
        encoding="utf-8",
    )
    result = asyncio.run(verify(tmp_path, [PYTEST], timeout_s=60))
    assert not result.passed and not result.flaky
    assert [failure.test for failure in result.failures] == ["test_b.py::test_second"]


def test_a_run_says_that_a_test_is_unstable(tmp_path: Path, repo: Path) -> None:
    # green before the run, red once after the edit, then green
    commit(repo, test_app=TEST_F, test_x=flaky_test(tmp_path / "runs", "(1,)"))
    report, roles, _ = go(tmp_path, repo)
    assert report.status == "done" and report.proof == "tests+review"
    assert roles.count("worker") == 1
    assert any("unstable" in note and "test_sometimes" in note for note in report.notes)


# --------------------------------------------------------------- reproductions
def test_a_red_neighbour_is_no_reproduction(tmp_path: Path, repo: Path) -> None:
    (repo / "app.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    commit(repo, test_old=BROKEN)
    report, _, _ = go(tmp_path, repo, "fix")
    assert report.status == "failed"
    assert "NOT reproduced" in report.steps[-1].detail


def test_many_old_failures_do_not_hide_the_reproduction(tmp_path: Path, repo: Path) -> None:
    many = "\n".join(f"def test_{n}():\n    assert 0\n" for n in range(12))
    commit(repo, test_aaa=many)
    report, *_ = go(tmp_path, repo, "fix", max_fixes=0)
    step = next(step for step in report.steps if step.kind == "expect-fail")
    assert step.status == "done", step.detail


def test_an_old_red_test_in_the_same_file_is_no_reproduction(tmp_path: Path, repo: Path) -> None:
    # the reproduction goes into test_app.py, where a test failed all along, and passes
    (repo / "app.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    commit(repo, test_app="def test_type():\n    assert 0\n")
    report, _, _ = go(tmp_path, repo, "fix", worker="repro-next-to-red")
    assert report.status == "failed"
    assert "NOT reproduced" in report.steps[-1].detail


# --------------------------------------------------------------------- details
def test_the_same_failure_reads_the_same_in_another_folder(tmp_path: Path) -> None:
    code = (
        "import pathlib\n\ndef test_x(tmp_path):\n"
        "    here = str(pathlib.Path(__file__).parent)\n"
        "    assert (here, tmp_path, object()) == VALUE\n"
    )
    found = []
    for number, value in enumerate((1, 1, 2)):
        root = tmp_path / f"copy {number}"
        root.mkdir()
        (root / "test_x.py").write_text(f"VALUE = {value}\n{code}", encoding="utf-8")
        # -vvv: otherwise pytest cuts long values in the middle, and where it cuts depends on the
        # length of the path (pytest-9, pytest-10)
        result = asyncio.run(verify(root, [[*PYTEST, "-vvv"]], timeout_s=60))
        found += result.failures
    first, second, other = found
    assert first.trace != second.trace and first.same_as(second), (first.trace, second.trace)
    assert not first.same_as(other)


def test_a_failure_knows_whether_the_task_names_it() -> None:
    failure = Failure("tests/test_api.py::TestLogin::test_bad[1-x]", "tests/test_api.py")
    for task in ("fix test_bad", "TestLogin is red", "see tests/test_api.py", "test_api fails"):
        assert failure.asked_for(task), task
    for task in ("fix test_bad_input", "the login is broken", ""):
        assert not failure.asked_for(task), task


def test_an_unknown_reason_is_not_the_same_reason() -> None:
    assert not Failure("t.py::test_x", "t.py").same_as(Failure("t.py::test_x", "t.py"))
    one = Failure.of("t.py::test_x", "t.py", "x" * 5000 + "middle" + "y" * 9000)
    other = Failure.of("t.py::test_x", "t.py", "x" * 5000 + "MIDDLE" + "y" * 9000)
    assert one.trace == other.trace and not one.same_as(other), "what was cut counts as well"
    cut = Failure.of("t.py::test_x", "t.py", "the first part", whole=False)
    assert cut.trace and not cut.same_as(cut)


def test_a_secret_is_masked_before_a_trace_is_cut(tmp_path: Path) -> None:
    token = "ghp_" + "a1B2" * 9
    for number in range(1780, 1900, 8):  # wherever the cut falls
        (tmp_path / f"test_{number}.py").write_text(
            f"def test_x():\n    raise ValueError('-' * {number} + ' {token} ' + '=' * 9000)\n",
            encoding="utf-8",
        )
    command = [part for part in PYTEST if "maxfail" not in part]
    result = asyncio.run(verify(tmp_path, [command], timeout_s=60))
    assert len(result.failures) == 15
    assert not any("a1B2" in failure.trace for failure in result.failures)


def test_long_traces_keep_the_test_and_the_error() -> None:
    trace = "def test_x():\n" + "noise\n" * 2000 + "E   the reason"
    text = describe([Failure(f"t.py::test_{n}", "t.py", trace) for n in range(12)])
    assert len(text) < 30_000
    assert text.count("def test_x") == text.count("the reason") == 10
    assert "t.py::test_11" in text


def test_what_pytest_reports(tmp_path: Path) -> None:
    folder = tmp_path / "tests"
    folder.mkdir()
    token = "ghp_" + "a1B2" * 9
    (folder / "test_a.py").write_text(
        "import pytest\n\n@pytest.fixture\ndef bad():\n    raise RuntimeError('no')\n\n"
        f"def test_setup(bad):\n    pass\n\ndef test_plain():\n    assert not '{token}'\n",
        encoding="utf-8",
    )
    result = asyncio.run(verify(tmp_path, [PYTEST], timeout_s=60))
    assert {failure.test for failure in result.failures} == {
        "tests/test_a.py::test_setup",
        "tests/test_a.py::test_plain",
    }
    assert {failure.file for failure in result.failures} == {"tests/test_a.py"}
    assert result.explained
    assert not any(token in failure.trace for failure in result.failures)
    cut = asyncio.run(verify(tmp_path, [[*PYTEST, "-x"]], timeout_s=60))
    assert len(cut.failures) == 1 and not cut.explained, "the rest was never run"
    (folder / "test_b.py").write_text("import nothing_like_that\n", encoding="utf-8")
    broken = asyncio.run(verify(tmp_path, [PYTEST], timeout_s=60))
    assert not broken.explained and broken.failures[0].file == "tests/test_b.py"
