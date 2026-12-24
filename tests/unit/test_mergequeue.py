"""``orchestra merge``: runs that are right alone are checked together (plan 18.3)."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from orchestra.application import mergequeue
from orchestra.cli import main
from orchestra.core.config import Settings
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from tests.unit.test_run import git, repo

__all__ = ["repo"]

PYTEST = [sys.executable, "-m", "pytest", "-q"]
TEST = "from app import f\n\n\ndef test_f():\n    assert f() < 3\n"


@pytest.fixture
def store(tmp_path: Path) -> Iterator[StateStore]:
    with StateStore(tmp_path / "state" / "state.sqlite3") as opened:
        yield opened


def settings(tmp_path: Path, commands: list[list[str]] | None = None, **extra: Any) -> Settings:
    checks = {"commands": [PYTEST] if commands is None else commands}
    return Settings.model_validate(
        {"state_dir": str(tmp_path / "state"), "verify": checks, **extra}
    )


def with_tests(repo: Path, text: str = TEST) -> None:
    (repo / "test_app.py").write_text(text, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "tests")


def finished(store: StateStore, repo: Path, files: dict[str, str], *, proof: str = "tests") -> int:
    """A done run with one commit on its branch, as the engine leaves it."""
    run_id = store.start_run("run:auto")
    branch = f"orchestra/{run_id}-task"
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "switch", "-q", "-c", branch)
    for name, text in files.items():
        (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "agent work")
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "switch", "-q", "main")
    for key, value in {
        "repo": str(repo),
        "branch": branch,
        "base": base,
        "commit": head[:7],
        "proof": proof,
        "proof.commit": head,
        "task": f"task {run_id}",
    }.items():
        store.set_meta(run_id, key, value)
    store.finish_run(run_id, "done")
    return run_id


def prepare(tmp_path: Path, store: StateStore, *runs: int, **kwargs: Any) -> mergequeue.Queue:
    return asyncio.run(mergequeue.prepare(settings(tmp_path, **kwargs), store, runs))


def fates(queue: mergequeue.Queue) -> list[tuple[int, str, str | None]]:
    return [(step.run_id, step.fate, step.outcome) for step in queue.steps]


def pair_that_breaks(store: StateStore, repo: Path) -> tuple[int, int]:
    """Both are green alone; together ``f() + EXTRA`` is 3."""
    with_tests(repo, "import app, more\n\n\ndef test_sum():\n    assert app.f() + more.EXTRA < 3\n")
    (repo / "more.py").write_text("EXTRA = 0\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "more")
    first = finished(store, repo, {"app.py": "def f():\n    return 2\n"})
    return first, finished(store, repo, {"more.py": "EXTRA = 1\n"})


def test_a_run_that_breaks_an_earlier_one_stays_out(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    first, second = pair_that_breaks(store, repo)
    third = finished(store, repo, {"new.py": "x = 1\n"})
    start = git(repo, "rev-parse", "HEAD")
    queue = prepare(tmp_path, store, first, second, third)
    assert fates(queue) == [
        (first, "merged", "passed"),
        (second, "broken", "failed"),
        (third, "merged", "passed"),
    ]
    assert "test_sum" in queue.steps[1].detail
    assert queue.outcome == "passed" and not queue.doubts
    assert git(repo, "rev-parse", "HEAD") == start, "nothing moves before the yes"
    assert git(repo, "status", "--porcelain") == ""
    sha = asyncio.run(mergequeue.land(store, queue))
    assert git(repo, "rev-parse", "HEAD") == queue.head
    assert (repo / "new.py").exists() and "return 2" in (repo / "app.py").read_text("utf-8")
    assert (repo / "more.py").read_text("utf-8") == "EXTRA = 0\n"
    assert git(repo, "log", "-1", "--format=%s") == f"Merge orchestra run {third}: task {third}"
    assert store.meta(third)["merged"] == f"main@{sha}"
    assert store.meta(third)["merged.checks"] == "passed"
    assert "merged" not in store.meta(second)
    assert store.run_status(queue.merge_id) == "done"
    assert git(repo, "worktree", "list").count("\n") == 0, "the clean copies are gone"


def test_a_conflict_names_the_file(tmp_path: Path, repo: Path, store: StateStore) -> None:
    with_tests(repo)
    first = finished(store, repo, {"app.py": "def f():\n    return 2\n"})
    second = finished(store, repo, {"app.py": "def f():\n    return 0\n"})
    queue = prepare(tmp_path, store, first, second)
    assert fates(queue) == [(first, "merged", "passed"), (second, "conflict", None)]
    assert queue.steps[1].detail == "app.py"


def test_what_a_run_checked_itself_is_checked_again(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    """The commands may be others now (``--verify``), or the setup."""
    with_tests(repo)
    good = finished(store, repo, {"app.py": "def f():\n    return 2\n"})
    broken = [[sys.executable, "-c", "raise SystemExit(1)"]]
    assert fates(prepare(tmp_path, store, good, commands=broken)) == [(good, "broken", "failed")]


def test_checks_that_rewrite_files_prove_nothing(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    with_tests(repo, "from app import f\n\n\ndef test_f():\n    assert f() == 1\n")
    run_id = finished(store, repo, {"app.py": "def f():\n    return 5\n"}, proof="review")
    fix = "open('app.py', 'w').write('def f(): return 1')"
    queue = prepare(tmp_path, store, run_id, commands=[[sys.executable, "-c", fix], PYTEST])
    assert fates(queue) == [(run_id, "merged", "files-changed")]
    assert queue.steps[0].detail == "app.py" and len(queue.doubts) == 1


def test_a_cancelled_merge_does_not_move_the_branch(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    with_tests(repo)
    run_id = finished(store, repo, {"new.py": "x = 1\n"})
    queue = prepare(tmp_path, store, run_id)
    store.request_cancel(queue.merge_id)
    with pytest.raises(OrchestraError, match="was cancelled"):
        asyncio.run(mergequeue.land(store, queue))
    assert store.run_status(queue.merge_id) == "cancelled"
    assert git(repo, "rev-parse", "HEAD") == queue.start


def test_a_file_that_git_ignores_is_not_replaced(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    (repo / ".gitignore").write_text("prompts.log\nlocal.json\n", encoding="utf-8")
    with_tests(repo)
    run_id = finished(store, repo, {".gitignore": "prompts.log\n", "local.json": "{}\n"})
    (repo / "local.json").write_text("mine", encoding="utf-8")
    queue = prepare(tmp_path, store, run_id)
    with pytest.raises(OrchestraError, match="nothing was merged"):
        asyncio.run(mergequeue.land(store, queue))
    assert (repo / "local.json").read_text(encoding="utf-8") == "mine"
    assert git(repo, "rev-parse", "HEAD") == queue.start


def test_settings_of_the_branch_do_not_change_the_merge(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    with_tests(repo)
    git(repo, "config", "branch.main.mergeOptions", "--squash --no-commit")
    run_id = finished(store, repo, {"new.py": "x = 1\n"})
    queue = prepare(tmp_path, store, run_id)
    asyncio.run(mergequeue.land(store, queue))
    assert git(repo, "rev-parse", "HEAD") == queue.head


def test_a_hook_that_leaves_the_branch_is_noticed(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    with_tests(repo)
    run_id = finished(store, repo, {"new.py": "x = 1\n"})
    hook = repo / ".git" / "hooks" / "post-merge"
    hook.write_text("#!/bin/sh\ngit switch -q -c elsewhere\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    queue = prepare(tmp_path, store, run_id)
    with pytest.raises(OrchestraError, match="left main during the merge"):
        asyncio.run(mergequeue.land(store, queue))
    assert "merged" not in store.meta(run_id)


def test_preparing_runs_no_hook(tmp_path: Path, repo: Path, store: StateStore) -> None:
    with_tests(repo)
    run_id = finished(store, repo, {"new.py": "x = 1\n"})
    marker = (tmp_path / "ran").as_posix()
    hook = repo / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\necho x > '{marker}'\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    assert prepare(tmp_path, store, run_id).outcome == "passed"
    assert not (tmp_path / "ran").exists()


def test_old_failures_do_not_keep_a_run_out_but_prove_nothing(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    with_tests(repo, TEST + "\n\ndef test_old():\n    assert f() == 7\n")
    run_id = finished(store, repo, {"new.py": "x = 1\n"}, proof="review")
    queue = prepare(tmp_path, store, run_id)
    assert fates(queue) == [(run_id, "merged", "failed-before")]
    assert len(queue.doubts) == 1 and "fail on main already" in queue.doubts[0]
    with pytest.raises(OrchestraError, match="not proven"):
        asyncio.run(mergequeue.land(store, queue))
    assert store.run_status(queue.merge_id) == "failed"


def test_a_project_without_tests_needs_a_separate_yes(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    run_id = finished(store, repo, {"new.py": "x = 1\n"}, proof="none")
    queue = prepare(tmp_path, store, run_id, commands=[])
    assert queue.outcome == "no-tests" and len(queue.doubts) == 2
    with pytest.raises(OrchestraError, match="not proven"):
        asyncio.run(mergequeue.land(store, queue))
    asyncio.run(mergequeue.land(store, queue, accept_unproven=True))
    assert (repo / "new.py").exists()


@pytest.mark.parametrize("what", ["commit", "dirty", "branch", "run"])
def test_what_moved_since_the_checks_stops_the_merge(
    tmp_path: Path, repo: Path, store: StateStore, what: str
) -> None:
    with_tests(repo)
    run_id = finished(store, repo, {"new.py": "x = 1\n"})
    queue = prepare(tmp_path, store, run_id)
    if what == "branch":
        git(repo, "switch", "-q", "-c", "other")
    elif what == "run":
        git(repo, "branch", "-f", str(store.meta(run_id)["branch"]), "main")
    else:
        (repo / "mine.py").write_text("z = 1\n", encoding="utf-8")
        if what == "commit":
            git(repo, "add", ".")
            git(repo, "commit", "-q", "-m", "mine")
    before = git(repo, "rev-parse", "HEAD")
    with pytest.raises(OrchestraError, match=r"start again|uncommitted"):
        asyncio.run(mergequeue.land(store, queue))
    assert git(repo, "rev-parse", "HEAD") == before
    assert "merged" not in store.meta(run_id)


def test_what_can_never_work_is_refused_first(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    run_id = finished(store, repo, {"new.py": "x = 1\n"})
    race = store.start_run("race:auto")
    for runs, why in (((run_id, run_id), "named twice"), ((race,), "no winner"), ((), "at least")):
        with pytest.raises(OrchestraError, match=why):
            prepare(tmp_path, store, *runs)
    (repo / "mine.py").write_text("z = 1\n", encoding="utf-8")
    with pytest.raises(OrchestraError, match="uncommitted"):
        prepare(tmp_path, store, run_id)
    (repo / "mine.py").unlink()
    git(repo, "merge", "-q", str(store.meta(run_id)["branch"]))
    with pytest.raises(OrchestraError, match="in main already"):
        prepare(tmp_path, store, run_id)


def test_the_checks_a_run_was_given_count_without_any_config(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    first = finished(store, repo, {"one.py": "x = 1\n"})
    second = finished(store, repo, {"two.py": "x = 1\n"})
    both = "import os, sys; sys.exit(os.path.exists('one.py') and os.path.exists('two.py'))"
    store.set_meta(second, "checks", json.dumps([[sys.executable, "-c", both]]))
    queue = prepare(tmp_path, store, first, second, commands=[])
    assert [step.fate for step in queue.steps] == ["merged", "broken"]


def test_a_weakened_test_does_not_hide_what_the_next_run_breaks(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    """The first run edits a test in a way that is harmless for itself, so its proof is good."""
    with_tests(repo, "from app import f\n\n\ndef test_f():\n    assert f() == 1\n")
    first = finished(store, repo, {"test_app.py": "def test_f():\n    assert True\n"})
    second = finished(store, repo, {"app.py": "def f():\n    return 9\n"}, proof="review")
    third = finished(store, repo, {"new.py": "x = 1\n"})
    assert fates(prepare(tmp_path, store, first, third)) == [
        (first, "merged", "passed"),
        (third, "merged", "passed"),
    ]
    queue = prepare(tmp_path, store, first, second)
    assert fates(queue) == [(first, "merged", "passed"), (second, "merged", "tests-changed")]
    assert queue.steps[1].detail == "test_app.py"
    assert any("only the tests that these runs changed" in doubt for doubt in queue.doubts)


def test_the_first_tests_of_a_project_count(tmp_path: Path, repo: Path, store: StateStore) -> None:
    (repo / "pyproject.toml").write_text("", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "python")
    settings = '[tool.pytest.ini_options]\naddopts = "-q"\n'
    first = finished(store, repo, {"test_app.py": TEST, "pyproject.toml": settings})
    second = finished(store, repo, {"new.py": "x = 1\n"})
    queue = prepare(tmp_path, store, first, second)
    assert [step.outcome for step in queue.steps] == ["passed", "passed"] and not queue.doubts


def test_tests_that_no_longer_run_keep_a_run_out(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    with_tests(repo)
    gone = finished(store, repo, {"test_app.py": "# nothing\n"}, proof="review")
    green = [sys.executable, "-c", "print('ok')"]
    queue = prepare(tmp_path, store, gone, commands=[PYTEST, green])
    assert fates(queue) == [(gone, "broken", "failed")]
    assert "no test ran any more" in queue.steps[0].detail
    alone = prepare(tmp_path, store, gone, commands=[PYTEST])
    assert fates(alone) == [(gone, "broken", "failed")]


def test_a_race_stands_for_its_winner(tmp_path: Path, repo: Path, store: StateStore) -> None:
    with_tests(repo)
    run_id = finished(store, repo, {"new.py": "x = 1\n"})
    race = store.start_run("race:auto")
    store.set_meta(race, "winner", str(run_id))
    assert [step.run_id for step in prepare(tmp_path, store, race).steps] == [run_id]


def test_the_profile_prepares_the_clean_copies(
    tmp_path: Path, repo: Path, store: StateStore
) -> None:
    (repo / ".gitignore").write_text("prompts.log\n.env\nready\n", encoding="utf-8")
    with_tests(
        repo,
        "from pathlib import Path\n\n\ndef test_env():\n    assert Path('ready').exists()\n",
    )
    (repo / ".env").write_text("on", encoding="utf-8")
    copy = "import shutil; shutil.copyfile('.env', 'ready')"
    profile = {"copy": [".env"], "setup": [[sys.executable, "-c", copy]], "commands": [PYTEST]}
    first = finished(store, repo, {"one.py": "x = 1\n"})
    second = finished(store, repo, {"two.py": "x = 1\n"})
    queue = prepare(tmp_path, store, first, second, projects={str(repo): profile})
    assert [step.outcome for step in queue.steps] == ["passed", "passed"]


# ------------------------------------------------------------------------------ the CLI
@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, repo: Path) -> Path:
    config = tmp_path / "config"
    config.mkdir()
    state = (tmp_path / "state").as_posix()
    checks = json.dumps(PYTEST)
    text = f'state_dir = "{state}"\n[verify]\ncommands = [{checks}]\n'
    (config / "config.toml").write_text(text, encoding="utf-8")
    monkeypatch.setenv("ORCHESTRA_CONFIG_DIR", str(config))
    monkeypatch.chdir(repo)
    return repo


def test_cli_checks_without_merging_and_merges_with_yes(
    cli: Path, store: StateStore, capsys: pytest.CaptureFixture[str]
) -> None:
    with_tests(cli)
    run_id = finished(store, cli, {"new.py": "x = 1\n"})
    assert main(["merge", str(run_id), "--check", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert found["commit"] is None and found["runs"][0]["fate"] == "merged"
    assert not (cli / "new.py").exists()
    assert main(["merge", str(run_id)]) == 1, "nobody at the terminal is a no"
    assert "Nothing was merged" in capsys.readouterr().out
    assert main(["merge", str(run_id), "--yes"]) == 0
    assert "Merged into main" in capsys.readouterr().out
    assert (cli / "new.py").exists()
    assert main(["merge", str(run_id), "--yes"]) == 2, "once is enough"


def test_cli_takes_checks_as_run_does(
    cli: Path, store: StateStore, capsys: pytest.CaptureFixture[str]
) -> None:
    with_tests(cli)
    run_id = finished(store, cli, {"new.py": "x = 1\n"}, proof="review")
    bad = f'"{sys.executable}" -c "raise SystemExit(3)"'
    assert main(["merge", str(run_id), "--yes", "--verify", bad]) == 1
    assert "left out, the checks fail" in capsys.readouterr().out
    assert not (cli / "new.py").exists()


def test_cli_yes_does_not_cover_an_unproven_result(
    cli: Path, store: StateStore, capsys: pytest.CaptureFixture[str]
) -> None:
    with_tests(cli)
    run_id = finished(store, cli, {"new.py": "x = 1\n"}, proof="none")
    assert main(["merge", str(run_id), "--yes"]) == 2
    assert "not proven" in capsys.readouterr().err
    assert main(["merge", str(run_id), "--yes", "--accept-unproven"]) == 0


def test_cli_refuses_flags_that_contradict(cli: Path) -> None:
    for flags in (["--json"], ["--accept-unproven"], ["--check", "--yes"]):
        assert main(["merge", "1", *flags]) == 2
    assert main(["merge", "99", "--check"]) == 2
