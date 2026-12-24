"""What a finished run may claim (ADR 0015): tests, a review, both or nothing."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra import race
from orchestra.application import branches
from orchestra.cli import main
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.gui import views
from orchestra.modes.run import RunEngine, RunReport
from orchestra.providers import Antigravity, ClaudeCode, Codex, Provider
from orchestra.roles import parse_roles
from orchestra.workspace import VerifyResult, verify
from tests.unit.test_batch import _write_config
from tests.unit.test_run import git, make, repo, settings

__all__ = ["repo"]


def go(
    tmp_path: Path,
    repo: Path,
    mode: str = "auto",
    *,
    worker: str = "solve",
    critic: str = "ok",
    spare: str | None = None,
    policy: str = "always",
    **options: Any,
) -> tuple[RunReport, StateStore]:
    """One run: codex works, agy reviews, ``spare`` adds Claude as a third vendor."""
    providers: dict[str, Provider] = {
        "codex": make(Codex, worker),
        "antigravity": make(Antigravity, critic),
    }
    if spare is not None:
        providers["claude-code"] = make(ClaudeCode, spare)
    store = StateStore(tmp_path / "s.sqlite3")
    engine = RunEngine(settings(tmp_path, critic=policy, **options), providers, store)  # type: ignore[arg-type]
    try:
        return asyncio.run(engine.run(mode, "make f return 2", repo)), store
    except BaseException:
        store.close()
        raise


def critics(store: StateStore, report: RunReport) -> list[tuple[str, str]]:
    found = store.attempts(report.run_id or 0)
    return [(a.provider, a.outcome) for a in found if a.role == "critic"]


def python_project(repo: Path, **files: str) -> None:
    (repo / "pyproject.toml").write_text("", encoding="utf-8")
    for name, text in files.items():
        (repo / f"{name}.py").write_text(text, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "python project")


# ----------------------------------------------------------------- the levels
def test_the_four_levels(tmp_path: Path, repo: Path) -> None:
    for name, critic, options, proof in (
        ("both", "ok", {}, "tests+review"),
        ("tests", "ok", {"policy": "never"}, "tests"),
        ("review", "ok", {"commands": []}, "review"),
        ("none", "no-review", {"commands": []}, "none"),
    ):
        report, store = go(tmp_path / name, repo, critic=critic, **options)
        with store:
            assert report.status == "done", (name, report.steps)
            assert report.proof == proof, name
            assert store.meta(report.run_id or 0)["proof"] == proof


def test_a_failed_critic_leaves_only_the_tests(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, critic="no-review")
    with store:
        assert report.proof == "tests"
        assert any("no other critic" in note for note in report.notes), report.notes
        body = git(repo, "log", "-1", "--format=%b", report.branch or "")
        assert "not reviewed" in body and "Proof: tests." in body


def test_only_finished_work_has_a_proof(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path / "a", repo, worker="stubborn", max_fixes=0)
    with store:
        assert report.status == "failed" and report.proof is None
        assert "proof" not in store.meta(report.run_id or 0)
    report, store = go(tmp_path / "b", repo, "plan")
    store.close()
    assert report.status == "done" and report.proof is None, "nothing was written"


def test_a_check_before_the_last_edit_proves_nothing(tmp_path: Path, repo: Path) -> None:
    (repo / "app.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    git(repo, "commit", "-qam", "green")
    base = settings(tmp_path)
    modes = {"early": {"steps": ["baseline", "docs"]}}
    custom = type(base).model_validate({**base.model_dump(), "modes": modes})
    store = StateStore(tmp_path / "s.sqlite3")
    with store:
        providers: Any = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
        report = asyncio.run(RunEngine(custom, providers, store).run("early", "notes", repo))
    assert report.status == "done", report.steps
    assert report.verification is not None and report.verification.proven
    assert report.proof == "none", "the baseline ran on the code before the edit"


# -------------------------------------------------------------- no tests at all
def test_a_project_without_tests_gets_no_repair_rounds(tmp_path: Path, repo: Path) -> None:
    python_project(repo)
    report, store = go(tmp_path, repo, commands=[])
    store.close()
    assert report.status == "done", report.steps
    assert not any(step.kind.startswith("repair") for step in report.steps)
    assert report.proof == "review"


def test_deleting_the_tests_is_not_a_project_without_tests(tmp_path: Path, repo: Path) -> None:
    python_project(repo, test_app="def test_ok():\n    assert True\n")
    report, store = go(tmp_path, repo, worker="delete-tests", commands=[], max_fixes=0)
    store.close()
    assert report.status == "failed" and report.commit is None
    assert report.proof is None


def test_test_mode_must_leave_a_test_that_runs(tmp_path: Path, repo: Path) -> None:
    python_project(repo)
    report, store = go(tmp_path, repo, "test", worker="empty-tests", commands=[], max_fixes=0)
    store.close()
    assert report.status == "failed", report.steps


def test_a_runner_without_tests_does_not_hide_the_next_one(tmp_path: Path) -> None:
    pytest_cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    ok = [sys.executable, "-c", "print('ok')"]
    bad = [sys.executable, "-c", "raise SystemExit(5)"]
    alone = asyncio.run(verify(tmp_path, [pytest_cmd], timeout_s=60))
    assert alone.nothing_ran and not alone.passed and not alone.proven
    assert alone.outcome == "no-tests"
    mixed = asyncio.run(verify(tmp_path, [pytest_cmd, ok], timeout_s=60))
    assert mixed.passed and mixed.proven and not mixed.nothing_ran
    failed = asyncio.run(verify(tmp_path, [pytest_cmd, bad], timeout_s=60))
    assert not failed.passed and not failed.nothing_ran, "exit 5 of another program is a failure"
    assert failed.outcome == "failed"


@pytest.mark.parametrize(
    ("command", "output", "empty"),
    [
        ("go test ./...", "?   \tm\t[no test files]\n", True),
        ("go test ./...", "ok  \tm\t0.01s [no tests to run]\n", True),
        ("go test ./...", "?   \tm\t[no test files]\nok  \tm/a\t0.01s\n", False),
        ("cargo test", "running 0 tests\n\ntest result: ok.\n\nrunning 0 tests\n", True),
        ("cargo test", "running 0 tests\n\nrunning 1 test\n\ntest result: ok. 1 passed\n", False),
        ("cargo test", "running 1 test\ntest result: ok. 0 passed; 0 failed; 1 ignored\n", True),
        ("cargo test", "running 1 test\n", True),
        ("cargo nextest run", "Summary [0.1s] 5 tests run: 5 passed, 0 skipped\n", False),
        ("go vet ./...", "", False),
        ("cargo test", "custom harness\n", False),
        ("make check", "no tests ran in 0.01s\n", True),
        ("make check", "all good\n", False),
        ("python -m pytest", "sss\n3 skipped in 0.02s\n", True),
        ("python -m pytest", "=== 1 passed, 3 skipped in 0.02s ===\n", False),
        ("python -m pytest -qq", "..\n", False),
        ("python -m pytest -qq", "..s.F.x        [100%]\n", False),
        ("python -m pytest -qq", "s         [100%]\n", True),
        ("python -m pytest", "", True),
        ("python -m pytest", "loading the app\n", True),
        ("python -m unittest", "Ran 2 tests in 0.001s\n\nOK (skipped=2)\n", True),
        ("python -m unittest", "Ran 2 tests in 0.001s\n\nOK (skipped=1)\n", False),
        ("python -m unittest", "Ran 0 tests in 0.000s\n\nOK\n", True),
        ("mvn -B test", "[INFO] No tests to run.\n", True),
        ("mvn -B test", "No tests to run.\nTests run: 4, Failures: 0\n", False),
        ("mvn -B test", "Tests run: 2, Failures: 0, Errors: 0, Skipped: 2\n", True),
        ("mvn -B test", "Tests are skipped.\n", True),
        ("mvn -q test", "", False),
    ],
)
def test_success_without_a_single_test(command: str, output: str, empty: bool) -> None:
    from orchestra.workspace import ran_no_tests

    assert ran_no_tests(command.split(), 0, output) is empty
    assert not ran_no_tests(command.split(), 1, output), "a failure stays a failure"


def test_code_that_ends_the_runner_is_not_a_pass(tmp_path: Path, repo: Path) -> None:
    """Exit code 0 before the first test, from the code under test."""
    test = "import app\n\ndef test_f():\n    assert app.f() == 2\n"
    python_project(repo, test_app=test)
    pytest_cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    report, store = go(tmp_path, repo, worker="exit-early-0", commands=[pytest_cmd], handoff=False)
    store.close()
    assert report.status == "failed" and report.commit is None
    assert report.verification is not None
    assert "ended before it could finish" in report.verification.log


def test_test_output_leaves_without_tokens(tmp_path: Path) -> None:
    token = "gh" + "p_" + "a1B2c3D4" * 5
    kind = "PRIVATE" + " KEY-----"
    key = f"-----BEGIN {kind}\nMIIEsecret\n-----END {kind}"
    code = f"print({token!r}); print({key!r})"
    result = asyncio.run(verify(tmp_path, [[sys.executable, "-c", code]], timeout_s=60))
    printed = result.log.split("$ ", 1)[1]
    assert "a1B2" not in printed and "MIIE" not in printed
    assert printed.count("[GitHub token removed]") == 2, "in the command and in its output"
    made_up = "q8Zr2Lm9Xc4Vb7Nk1Pw6Tj3H"
    code = f"print('DB_' + 'PASSWORD=' + {made_up[:12]!r} + {made_up[12:]!r})"
    result = asyncio.run(verify(tmp_path, [[sys.executable, "-c", code]], timeout_s=60))
    assert made_up not in result.log and "DB_PASSWORD=[secret removed]" in result.log
    # a token on the edge of what is kept
    code = f"print('x' * 9000 + ' ' + {token!r} + ' ' + 'y' * 19980)"
    result = asyncio.run(verify(tmp_path, [[sys.executable, "-c", code]], timeout_s=60))
    assert "D4" not in result.log


def test_quiet_output_with_windows_line_ends(tmp_path: Path) -> None:
    code = "import sys; sys.stdout.buffer.write(b'.x.      [100%]\\r\\n')"
    quiet = [sys.executable, "-c", code, "pytest"]
    assert asyncio.run(verify(tmp_path, [quiet], timeout_s=60)).proven


def test_no_commands_is_not_a_pass(tmp_path: Path) -> None:
    result = asyncio.run(verify(tmp_path, [], timeout_s=60))
    assert result.skipped and not result.proven and result.outcome == "no-tests"


# ------------------------------------------------------------------ the critic
def test_a_failed_critic_is_replaced_once(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, critic="no-review", spare="ok")
    with store:
        assert report.proof == "tests+review"
        assert report.roles["critic"].startswith("claude-code")
        assert store.meta(report.run_id or 0)["role.critic"].startswith("claude-code")
        assert critics(store, report) == [("antigravity", "quota"), ("claude-code", "success")]
        assert any("reviewed instead" in note for note in report.notes)


def test_a_second_failing_critic_ends_the_search(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, critic="no-review", spare="no-review")
    with store:
        assert report.status == "done" and report.proof == "tests"
        assert [name for name, _ in critics(store, report)] == ["antigravity", "claude-code"]
        assert report.roles["critic"].startswith("antigravity")


def test_the_author_never_replaces_the_critic(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, critic="no-review")
    with store:
        assert "codex" not in [name for name, _ in critics(store, report)]


def test_findings_on_repaired_code_do_not_block(tmp_path: Path, repo: Path) -> None:
    # critic = "on-failure": it saw the broken version, the repaired one passes the tests
    providers: Any = {"codex": make(Codex, "buggy"), "antigravity": make(Antigravity, "findings")}
    chosen = settings(tmp_path, critic="on-failure", handoff=False)
    with StateStore(tmp_path / "s.sqlite3") as store:
        report = asyncio.run(RunEngine(chosen, providers, store).run("auto", "f", repo))
    assert report.status == "done", report.notes
    assert any("nobody asked it" in note and "Off-by-one" in note for note in report.notes)
    assert report.proof == "tests"


def test_docs_mode_reviews_once(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, "docs")
    with store:
        assert report.proof == "review"
        assert len(critics(store, report)) == 1


# ------------------------------------------------------------------------ race
def test_a_lone_finisher_without_tests_did_not_win_by_tests(tmp_path: Path, repo: Path) -> None:
    providers: Any = {
        "codex": make(Codex, "solve"),
        "claude-code": make(ClaudeCode, "lazy"),
        "antigravity": make(Antigravity),
    }
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(settings(tmp_path, commands=[]), providers, store)
        found = asyncio.run(
            race.run_race(engine, "auto", "make f return 2", repo, parse_roles("codex,claude"))
        )
    assert found.winner == 0 and found.decided_by == "walkover"
    winner = found.entries[0]
    assert winner.report is not None and winner.report.proof == "none"
    assert not winner.tested


# --------------------------------------------------------------- what is shown
def test_the_window_gets_the_proof(tmp_path: Path) -> None:
    report = RunReport(1, "auto", "t", "done", verification=VerifyResult(True, "", ()))
    report.proof = "none"
    shown = views.run_report(report)
    assert shown["proof"] == "none" and shown["checks"] == "no-tests"
    assert "verified" not in shown, "the old field said true when nothing ran"
    report.verification = VerifyResult(False, "1 failed", ("pytest",), 1)
    assert views.run_report(report)["checks"] == "failed"
    report.verification = None
    assert views.run_report(report)["checks"] is None


def test_the_terminal_json_and_history_agree(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(tmp_path)
    command = ["run", "--cwd", str(repo), "--critic", "never", "make f return 2"]
    assert main([*command[:-1], "--json", command[-1]]) == 0
    found = json.loads(capsys.readouterr().out)
    assert found["proof"] == "none"
    assert found["verification"] == {"passed": False, "outcome": "no-tests", "commands": []}
    assert main(command) == 0
    out = capsys.readouterr().out
    assert "proof: none" in out
    assert main(["history", "--json"]) == 0
    assert [row["proof"] for row in json.loads(capsys.readouterr().out)] == ["none", "none"]
    assert main(["history"]) == 0
    assert "none" in capsys.readouterr().out
    assert main(["history", str(found["run_id"])]) == 0
    assert "proof     none" in capsys.readouterr().out


# ----------------------------------------------------------------------- merge
def test_merging_unproven_work_needs_its_own_yes(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, critic="no-review", commands=[])
    run_id = report.run_id or 0
    with store:
        (repo / "prompts.log").unlink(missing_ok=True)
        target = asyncio.run(branches.merge_target(store, run_id))
        assert target.proof == "none" and target.unproven
        head = target.head
        with pytest.raises(OrchestraError, match="nothing checked"):
            asyncio.run(branches.merge(store, run_id, into="main", head=head))
        assert git(repo, "log", "--oneline").count("\n") == 0, "nothing was merged"
        merged = branches.merge(store, run_id, into="main", head=head, accept_unproven=True)
        assert asyncio.run(merged)


def test_a_run_from_before_the_proof_counts_as_unproven(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo)
    with store:
        run_id = report.run_id or 0
        assert not asyncio.run(branches.merge_target(store, run_id)).unproven
        store.set_meta(run_id, "proof", "")
        target = asyncio.run(branches.merge_target(store, run_id))
        assert target.proof is None and target.unproven


def test_a_branch_that_moved_lost_its_proof(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo)
    worktree = Path(report.worktree or "")
    (worktree / "app.py").write_text("def f():\n    return 3\n", encoding="utf-8")
    git(worktree, "commit", "-qam", "something later")
    with store:
        run_id = report.run_id or 0
        target = asyncio.run(branches.merge_target(store, run_id))
        assert target.proof is None and target.unproven
        agreed = store.meta(run_id)["proof.commit"]
        late = branches.merge(store, run_id, into="main", head=agreed, accept_unproven=True)
        with pytest.raises(OrchestraError, match="moved since you agreed"):
            asyncio.run(late)


# --------------------------------------------------------- evidence and content
def test_checks_that_rewrite_the_code_prove_nothing(tmp_path: Path, repo: Path) -> None:
    sly = "import app, time; open('app.py', 'a').write(f'# {time.time_ns()}\\n')"
    report, store = go(tmp_path, repo, policy="never", commands=[[sys.executable, "-c", sly]])
    store.close()
    assert report.status == "done" and report.proof == "none"
    assert any("changed after the checks" in note for note in report.notes)


def test_checks_that_write_a_file_once_run_again(tmp_path: Path, repo: Path) -> None:
    snapshot = "import app; open('snapshot.txt', 'w').write(str(app.f()))"
    report, store = go(tmp_path, repo, commands=[[sys.executable, "-c", snapshot]])
    store.close()
    assert report.proof == "tests+review"


def test_edits_while_the_commit_question_is_open_drop_the_proof(tmp_path: Path, repo: Path) -> None:
    def person(question: str) -> bool:
        if question.startswith("Commit"):
            [tree] = (tmp_path / "state" / "worktrees").iterdir()
            (tree / "app.py").write_text("def f():\n    return 9\n", encoding="utf-8")
        return True

    providers: Any = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(settings(tmp_path), providers, store, confirm=person)
        report = asyncio.run(engine.run("auto", "make f return 2", repo))
    assert report.status == "done" and report.proof == "none"


def test_removing_the_project_file_does_not_remove_the_checks(tmp_path: Path, repo: Path) -> None:
    python_project(repo, test_app="import app\n\ndef test_f():\n    assert app.f() == 1\n")
    report, store = go(tmp_path, repo, worker="delete-config", commands=[], max_fixes=0)
    store.close()
    assert report.verification is not None and len(report.verification.commands) == 1
    assert report.verification.outcome == "failed"
    assert report.status == "failed" and report.commit is None


def test_resume_keeps_the_checks_found_before_the_edits(tmp_path: Path, repo: Path) -> None:
    python_project(repo, test_app="import app\n\ndef test_f():\n    assert app.f() == 1\n")
    report, store = go(tmp_path, repo, worker="delete-config", commands=[], max_fixes=0)
    providers: Any = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    with store:
        for known in (True, False):
            if not known:  # a run from before the commands were recorded
                store.set_meta(report.run_id or 0, "checks", "[]")
                store._db.execute("DELETE FROM run_meta WHERE key = 'checks'")
            engine = RunEngine(settings(tmp_path, commands=[], max_fixes=0), providers, store)
            resumed = asyncio.run(engine.resume(report.run_id or 0))
            assert resumed.status == "failed", known
            assert resumed.verification is not None and resumed.verification.commands


def test_an_open_objection_is_not_forgotten(tmp_path: Path, repo: Path) -> None:
    # the critic blocks a green version, the worker "repairs", and then no critic is left to
    # look again
    check = [sys.executable, "-c", "import app; assert app.f() > 1"]
    options: dict[str, Any] = {"commands": [check], "handoff": False}
    report, store = go(tmp_path, repo, worker="buggy", critic="findings-once", **options)
    with store:
        assert report.status == "failed" and report.commit is None, report.steps
        assert any("no critic could check the repair" in note for note in report.notes)
        assert report.review is not None and report.review.findings, "the findings are shown"
        providers: Any = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
        engine = RunEngine(settings(tmp_path), providers, store)
        resumed = asyncio.run(engine.resume(report.run_id or 0))
        assert resumed.status == "done" and resumed.proof == "tests+review", resumed.notes
