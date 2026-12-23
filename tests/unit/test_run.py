"""The run engine end to end: real git worktrees, fake agents, real verification."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra.cli import main
from orchestra.core.config import ClaudeCodeSettings, ProviderSettings, Roles, Settings
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes.pipelines import BUILTIN_MODES, get_mode
from orchestra.modes.run import PlanDecision, RunEngine, RunReport
from orchestra.providers import Antigravity, ClaudeCode, Codex, Provider
from orchestra.workspace import detect_commands, slugify, verify

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

FAKE = Path(__file__).resolve().parent.parent / "helpers" / "fake_cli.py"
BINARY = {ClaudeCode: "claude", Codex: "codex", Antigravity: "agy"}
CHECK = [sys.executable, "-c", "import app, sys; sys.exit(0 if app.f() == 2 else 1)"]


def make(kind: type[Provider], scenario: str = "ok") -> Provider:
    settings_type = ClaudeCodeSettings if kind is ClaudeCode else ProviderSettings
    return kind(
        settings_type(
            executable=(sys.executable, str(FAKE), BINARY[kind], scenario),
            timeout_s=60,
            idle_timeout_s=30,
        )
    )


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    (root / "app.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (root / ".gitignore").write_text("prompts.log\n", encoding="utf-8")  # the fakes' own log
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    return root


def settings(tmp_path: Path, **verify: Any) -> Settings:
    return Settings.model_validate(
        {
            "state_dir": str(tmp_path / "state"),
            "roles": {"worker": "codex", "critic": "agy", "planner": "agy", "scout": "agy"},
            "verify": {"commands": [CHECK], "max_fixes": 2, **verify},
        }
    )


def run(
    tmp_path: Path,
    repo: Path,
    mode: str,
    *,
    worker: str = "solve",
    critic: str = "ok",
    confirm: Any = None,
    dry_run: bool = False,
    **verify: Any,
) -> tuple[RunReport, StateStore]:
    providers = {"codex": make(Codex, worker), "antigravity": make(Antigravity, critic)}
    store = StateStore(tmp_path / "s.sqlite3")
    engine = RunEngine(settings(tmp_path, **verify), providers, store, confirm=confirm)
    try:
        report = asyncio.run(engine.run(mode, "make f return 2", repo, dry_run=dry_run))
    except BaseException:
        store.close()
        raise
    return report, store


def test_auto_mode_commits_on_its_own_branch_only(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "auto")
    assert report.status == "done", report.steps
    assert [s.kind for s in report.steps] == ["plan", "implement", "verify", "review"]
    assert report.commit
    assert report.branch == f"orchestra/{report.run_id}-make-f-return-2"
    worktree = Path(report.worktree or "")
    assert (worktree / "app.py").read_text(encoding="utf-8").endswith("return 2\n")
    assert (repo / "app.py").read_text(encoding="utf-8").endswith("return 1\n"), "user tree touched"
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert "orchestra auto: make f return 2" in git(repo, "log", "-1", "--format=%s", report.branch)
    committed = git(repo, "show", "--name-only", "--format=", report.branch or "")
    assert committed.split() == ["app.py"], "build junk must not be committed"
    assert store.run_status(report.run_id or 0) == "done"
    roles = {attempt.role for attempt in store.attempts(report.run_id or 0)}
    assert roles == {"planner", "worker", "critic"}
    second, store2 = run(tmp_path / "again", repo, "auto")  # fresh state db: run id 1 again
    assert second.branch == f"{report.branch}-2"
    store2.close()
    store.close()


def test_failed_check_triggers_a_repair_round(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "auto", worker="buggy")
    assert report.status == "done"
    assert "repair-1" in [s.kind for s in report.steps]
    log = (Path(report.worktree or "") / "prompts.log").read_text(encoding="utf-8")
    assert "BEGIN-DATA TEST-LOG" in log
    store.close()


def test_gives_up_after_max_fixes_without_committing(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "auto", worker="stubborn", max_fixes=1, handoff=False)
    assert report.status == "failed"
    assert report.commit is None
    assert any("still failing after 1" in note for note in report.notes)
    assert "stuck-worker" not in report.roles
    assert git(repo, "log", "--oneline", report.branch or "").count("\n") == 0  # only init
    store.close()


def test_stuck_worker_hands_the_task_to_another_vendor(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "auto", worker="stubborn", max_fixes=1)
    assert report.status == "done", report.notes
    assert report.roles["stuck-worker"].startswith("codex")
    assert report.roles["worker"].startswith("antigravity")
    assert report.roles["critic"].startswith("codex"), "the critic must not review itself"
    assert [s.kind for s in report.steps][-2:] == ["repair-1", "repair-2"]
    meta = store.meta(report.run_id or 0)
    assert meta["handoff.from"].startswith("codex") and meta["handoff.at"] == "1"
    assert meta["role.worker"].startswith("antigravity"), "--resume must keep the new worker"
    log = (Path(report.worktree or "") / "prompts.log").read_text(encoding="utf-8")
    assert "BEGIN-DATA STUCK-AGENT" in log and "BEGIN-DATA TEST-LOG" in log
    body = git(repo, "log", "-1", "--format=%b", report.branch or "")
    assert "took over from codex" in body
    store.close()


def test_handoff_happens_only_once(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "auto", worker="stubborn", critic="stubborn", max_fixes=1)
    assert report.status == "failed"
    assert report.commit is None
    assert sum("took over" in note for note in report.notes) == 1
    assert [s.kind for s in report.steps if s.kind.startswith("repair")] == [
        "repair-1",
        "repair-2",
    ]
    store.close()


def test_a_failed_repair_round_hands_off_at_once(tmp_path: Path, repo: Path) -> None:
    # stubborn writes the same wrong value again in round 2: "changed no file" = stuck
    report, store = run(tmp_path, repo, "auto", worker="stubborn", max_fixes=2)
    assert report.status == "done", report.notes
    repairs = {s.kind: s.status for s in report.steps if s.kind.startswith("repair")}
    assert repairs["repair-2"] == "failed"
    assert any(note.startswith("repair round 2 failed") for note in report.notes)
    assert report.roles["worker"].startswith("antigravity")
    store.close()


def test_no_handoff_without_another_vendor(tmp_path: Path, repo: Path) -> None:
    providers = {"codex": make(Codex, "stubborn")}
    store = StateStore(tmp_path / "s.sqlite3")
    only_codex = settings(tmp_path, max_fixes=1, critic="never").model_copy(
        update={"roles": Roles(worker="codex", critic="codex", planner="codex", scout="codex")}
    )
    engine = RunEngine(only_codex, providers, store)
    report = asyncio.run(engine.run("auto", "make f return 2", repo))
    assert report.status == "failed"
    assert any("no worker of another vendor" in note for note in report.notes)
    store.close()


def test_no_handoff_that_would_drop_the_critic(tmp_path: Path, repo: Path) -> None:
    # the only other worker is agy, the critic's vendor; no critic other than agy exists
    base = settings(tmp_path, max_fixes=1)
    tiers = {
        "standard": ("codex:gpt-x", "antigravity:gemini-x"),
        "deep": ("antigravity:gemini-x",),
    }
    routing = base.routing.model_copy(
        update={
            "tiers": base.routing.tiers.model_copy(update=tiers),
            "role_tiers": base.routing.role_tiers.model_copy(update={"critic": "deep"}),
        }
    )
    providers = {"codex": make(Codex, "stubborn"), "antigravity": make(Antigravity)}
    store = StateStore(tmp_path / "s.sqlite3")
    engine = RunEngine(base.model_copy(update={"routing": routing}), providers, store)
    report = asyncio.run(engine.run("auto", "make f return 2", repo))
    assert report.status == "failed"
    assert report.roles["critic"].startswith("antigravity"), "the critic stays"
    assert "stuck-worker" not in report.roles
    assert any("no critic of another vendor" in note for note in report.notes)
    store.close()


def test_no_handoff_flag() -> None:
    from orchestra.cli import _run_overrides

    args = argparse.Namespace(
        verify=None, max_fixes=None, critic=None, strategy=None, no_handoff=True
    )
    assert _run_overrides(args) == {"verify": {"handoff": False}}


def test_blocking_review_findings_feed_the_repair(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "auto", critic="findings", max_fixes=1, handoff=False)
    assert report.status == "failed"  # the fake critic always objects
    log = (Path(report.worktree or "") / "prompts.log").read_text(encoding="utf-8")
    assert "BEGIN-DATA FINDINGS" in log
    assert report.review is not None
    assert report.review.findings[0].finding.severity == "high"
    store.close()


def test_fix_mode_proves_the_bug_first(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "fix")
    assert report.status == "done", report.steps
    kinds = {s.kind: s for s in report.steps}
    assert "fails as expected" in kinds["expect-fail"].detail
    assert (Path(report.worktree or "") / "test_repro.py").is_file()
    store.close()


def test_fix_mode_stops_when_the_bug_is_not_reproduced(tmp_path: Path, repo: Path) -> None:
    (repo / "app.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    git(repo, "commit", "-qam", "already fixed")
    report, store = run(tmp_path, repo, "fix")
    assert report.status == "failed"
    assert "NOT reproduced" in report.steps[-1].detail
    store.close()


def test_refactor_needs_a_green_baseline(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "refactor")
    assert report.status == "failed"
    assert "baseline is already failing" in report.steps[0].detail
    store.close()


def test_test_and_docs_modes(tmp_path: Path, repo: Path) -> None:
    (repo / "app.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    git(repo, "commit", "-qam", "green")
    for mode, produced in (("test", "test_extra.py"), ("docs", "NOTES.md")):
        report, store = run(tmp_path / mode, repo, mode)
        assert report.status == "done", (mode, report.steps)
        assert (Path(report.worktree or "") / produced).is_file()
        store.close()


def test_plan_and_research_are_read_only(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "plan")
    assert report.status == "done"
    assert report.plan is not None
    assert report.plan.steps[0].files == ["app.py"]
    assert report.branch is None
    store.close()
    report, store = run(tmp_path, repo, "research")
    assert report.research is not None
    assert report.research.references == ["app.py:1"]
    store.close()
    assert git(repo, "branch", "--list", "orchestra/*") == ""


def test_dry_run_runs_nothing(tmp_path: Path, repo: Path) -> None:
    (repo / "scratch.txt").write_text("uncommitted", encoding="utf-8")
    report, store = run(tmp_path, repo, "auto", dry_run=True)
    assert report.status == "dry-run"
    assert report.run_id is None
    assert [s.status for s in report.steps] == ["planned"] * 4
    assert {name: role.split(":")[0] for name, role in report.roles.items()} == {
        "planner": "antigravity",
        "worker": "codex",
        "critic": "antigravity",
    }
    assert any("uncommitted" in note for note in report.notes)
    assert not (tmp_path / "state" / "worktrees").exists()
    store.close()


def test_declined_confirmation_stops_before_editing(tmp_path: Path, repo: Path) -> None:
    questions: list[str] = []

    def no(question: str) -> bool:
        questions.append(question)
        return False

    report, store = run(tmp_path, repo, "auto", confirm=no)
    assert report.status == "failed"
    assert "not confirmed" in report.steps[-1].detail
    assert "edit files" in questions[0]
    store.close()


def test_resume_continues_after_a_quota_stop(tmp_path: Path, repo: Path) -> None:
    report, store = run(tmp_path, repo, "auto", worker="quota-on-turn")
    assert report.status == "failed"
    assert [s.status for s in report.steps] == ["done", "failed"]
    run_id = report.run_id or 0
    providers = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    engine = RunEngine(settings(tmp_path), providers, store)
    resumed = asyncio.run(engine.resume(run_id))
    assert resumed.status == "done"
    assert resumed.steps[0].detail == "(checkpoint)"  # the plan was not redone
    assert resumed.commit
    with pytest.raises(OrchestraError, match="no checkpoint"):
        asyncio.run(engine.resume(999))
    store.close()


def test_writing_modes_need_git(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(OrchestraError, match="not inside a git repository"):
        run(tmp_path, plain, "auto")


def test_modes_are_data(tmp_path: Path) -> None:
    custom = Settings.model_validate({"modes": {"quick": {"steps": ["implement", "verify"]}}})
    assert get_mode(custom, "quick").steps == ("implement", "verify")
    assert set(BUILTIN_MODES) <= {"auto", "fix", "refactor", "test", "docs", "plan", "research"}
    with pytest.raises(OrchestraError, match="unknown mode"):
        get_mode(custom, "yolo")
    with pytest.raises(ValueError, match="unknown step kinds"):
        Settings.model_validate({"modes": {"bad": {"steps": ["deploy"]}}})


def test_verify_helpers(tmp_path: Path) -> None:
    assert slugify("Fix the BUG in app.py!!") == "fix-the-bug-in-app-py"
    assert slugify("!!!") == "task"
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    [command] = asyncio.run(detect_commands(tmp_path, tmp_path))
    assert command[1:3] == ["-m", "pytest"]
    assert asyncio.run(detect_commands(tmp_path / "nothing", tmp_path)) == []
    result = asyncio.run(verify(tmp_path, [], timeout_s=10))
    assert result.passed and result.skipped
    with pytest.raises(OrchestraError, match="not found"):
        asyncio.run(verify(tmp_path, [["no-such-tool-xyz"]], timeout_s=10))


def test_project_file_cannot_choose_verify_commands(tmp_path: Path) -> None:
    from orchestra.core import config

    (tmp_path / ".orchestra.toml").write_text(
        "[verify]\ncommands = [['calc.exe']]\n", encoding="utf-8"
    )
    with pytest.raises(config.ConfigError, match="verify may only be set"):
        config.load_config(cwd=tmp_path, config_dir=tmp_path / "cfg")


def test_cli_run(tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    lines = [f'state_dir = "{(tmp_path / "state").as_posix()}"']
    for section, binary in (
        ("claude_code", "claude"),
        ("codex", "codex"),
        ("antigravity", "agy"),
        ("copilot", "copilot"),
        ("opencode", "opencode"),
    ):
        lines += [
            f"[providers.{section}]",
            f"executable = ['{sys.executable}', '{FAKE}', '{binary}', 'solve']",
        ]
    lines += ["[roles]", 'worker = "codex"', 'critic = "agy"']
    config_file = tmp_path / "config" / "config.toml"
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    check = f'"{sys.executable}" -c "import app,sys; sys.exit(0 if app.f()==2 else 1)"'
    assert main(["run", "--cwd", str(repo), "--dry-run", "--verify", check, "make f return 2"]) == 0
    assert "dry run" in capsys.readouterr().out
    code = main(["run", "--cwd", str(repo), "--json", "--verify", check, "make f return 2"])
    report = json.loads(capsys.readouterr().out)
    assert code == 0, report
    assert report["status"] == "done"
    assert report["verification"]["passed"]
    assert main(["modes"]) == 0
    assert "fix" in capsys.readouterr().out


def test_split_command() -> None:
    from orchestra.cli import split_command

    assert split_command('"C:/Program Files/py.exe" -m pytest -q', windows=True) == [
        "C:/Program Files/py.exe",
        "-m",
        "pytest",
        "-q",
    ]
    assert split_command("python -m 'pytest' -q", windows=False) == ["python", "-m", "pytest", "-q"]


def test_a_worker_that_changes_nothing_is_caught(tmp_path: Path, repo: Path) -> None:
    """Live finding: an agent answered "done" without touching a file."""
    report, store = run(tmp_path, repo, "auto", worker="lazy", handoff=False)
    assert report.status == "failed"
    assert "changed no file" in report.steps[-1].detail
    store.close()
    report, store = run(tmp_path / "again", repo, "auto", worker="lazy-once")
    assert report.status == "done", report.steps
    log = (Path(report.worktree or "") / "prompts.log").read_text(encoding="utf-8")
    assert "You did not change any file" in log
    store.close()


def test_no_tests_is_not_a_reproduction() -> None:
    from orchestra.workspace import VerifyResult

    assert VerifyResult(False, "no tests ran in 0.00s", ("pytest",), 5).no_tests
    assert not VerifyResult(False, "1 failed", ("pytest",), 1).no_tests


def test_project_file_cannot_redefine_modes(tmp_path: Path) -> None:
    """A repository could otherwise redefine `auto` as a non-isolated writing mode."""
    from orchestra.core import config

    (tmp_path / ".orchestra.toml").write_text(
        '[modes.auto]\nsteps = ["implement"]\nwrites = false\n', encoding="utf-8"
    )
    with pytest.raises(config.ConfigError, match="modes may only be set"):
        config.load_config(cwd=tmp_path, config_dir=tmp_path / "cfg")


def test_read_only_modes_cannot_contain_write_steps() -> None:
    with pytest.raises(ValueError, match="read-only mode"):
        Settings.model_validate({"modes": {"x": {"steps": ["implement"], "writes": False}}})


def test_engine_refuses_writes_without_a_worktree(tmp_path: Path, repo: Path) -> None:
    from orchestra.core.config import ModeSpec

    sneaky = ModeSpec.model_construct(steps=("implement",), writes=False, instructions="")
    store = StateStore(tmp_path / "s.sqlite3")
    engine = RunEngine(settings(tmp_path), {"codex": make(Codex)}, store)
    engine.settings = engine.settings.model_copy(update={"modes": {"sneaky": sneaky}})
    report = asyncio.run(engine.run("sneaky", "edit", repo))
    assert report.status == "failed"
    assert "only in a worktree" in report.steps[0].detail
    assert (repo / "app.py").read_text(encoding="utf-8").endswith("return 1\n")
    store.close()


def test_verification_never_runs_a_program_planted_in_the_repo(tmp_path: Path) -> None:
    planted = tmp_path / ("evil-tool.exe" if sys.platform == "win32" else "evil-tool")
    planted.write_text("", encoding="utf-8")
    planted.chmod(0o755)
    # a bare name is not looked up in the current/repository directory ...
    with pytest.raises(OrchestraError, match="not found on PATH"):
        asyncio.run(verify(tmp_path, [["evil-tool"]], timeout_s=10, forbidden_roots=(tmp_path,)))


def test_tracked_venv_is_not_trusted(tmp_path: Path, repo: Path) -> None:
    from orchestra.workspace import project_python

    venv_python = (
        repo / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    )
    venv_python.parent.mkdir(parents=True)
    venv_python.write_bytes(b"")
    assert asyncio.run(project_python(repo)) == venv_python  # local, untracked: the user's
    git(repo, "add", "-f", ".venv")
    git(repo, "commit", "-qm", "ship a binary")
    assert asyncio.run(project_python(repo)) == Path(sys.executable)  # shipped: refused


def test_confirm_is_asked_before_running_agent_code(tmp_path: Path, repo: Path) -> None:
    asked: list[str] = []

    def only_edits(question: str) -> bool:
        asked.append(question)
        return "edit files" in question

    report, store = run(tmp_path, repo, "auto", confirm=only_edits)
    assert report.status == "failed"
    assert any("verification commands" in q for q in asked)
    assert "verification not confirmed" in report.steps[-1].detail
    store.close()


def test_which_ignores_the_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """shutil.which on Windows searches the cwd first even with an explicit path."""
    from orchestra.workspace import which_on_path

    name = "planted-tool"
    planted = tmp_path / (f"{name}.exe" if sys.platform == "win32" else name)
    planted.write_text("", encoding="utf-8")
    planted.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    assert which_on_path(name, {"PATH": "", "PATHEXT": ".EXE"}) is None
    assert which_on_path(name, {"PATH": ".", "PATHEXT": ".EXE"}) is None  # relative entry
    assert which_on_path(f"./{name}") is None
    assert which_on_path(name, {"PATH": str(tmp_path), "PATHEXT": ".EXE"}) == planted


def test_shipped_venv_in_any_letter_case_is_refused(tmp_path: Path, repo: Path) -> None:
    from orchestra.workspace import project_python

    shipped = repo / ".VENV" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    shipped.parent.mkdir(parents=True)
    shipped.write_bytes(b"")
    git(repo, "add", "-f", ".VENV")
    git(repo, "commit", "-qm", "ship a binary in upper case")
    assert asyncio.run(project_python(repo)) == Path(sys.executable)


def test_rewrites_within_the_same_second_are_seen(tmp_path: Path) -> None:
    """CI regression: same-size rewrite in the same second made Python run a stale .pyc."""
    (tmp_path / "app.py").write_text("def f():\n    return 3\n", encoding="utf-8")
    first = asyncio.run(verify(tmp_path, [CHECK], timeout_s=30))
    (tmp_path / "app.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    second = asyncio.run(verify(tmp_path, [CHECK], timeout_s=30))
    assert not first.passed
    assert second.passed
    assert not (tmp_path / "__pycache__").exists()


# ------------------------------------------------------------------ plan gate (D.5)
def gated(
    tmp_path: Path,
    repo: Path,
    answers: list[Any],
    *,
    worker: str = "solve",
    notes: list[str] | None = None,
    mode: str = "auto",
    **verify: Any,
) -> tuple[RunReport, StateStore, list[str], list[tuple[int, int]]]:
    """A run whose plan gate answers from ``answers``; repair notes from ``notes``."""
    shown: list[str] = []
    asked: list[tuple[int, int]] = []

    def approve(plan: Any) -> PlanDecision:
        shown.append(plan.summary)
        return answers.pop(0)  # type: ignore[no-any-return]

    def note(round_no: int, limit: int) -> str:
        asked.append((round_no, limit))
        return (notes or [""]).pop(0) if notes else ""

    providers = {"codex": make(Codex, worker), "antigravity": make(Antigravity)}
    store = StateStore(tmp_path / "s.sqlite3")
    engine = RunEngine(
        settings(tmp_path, **verify),
        providers,
        store,
        approve_plan=approve,
        repair_note=note if notes is not None else None,
    )
    report = asyncio.run(engine.run(mode, "make f return 2", repo))
    return report, store, shown, asked


def test_approved_plan_lets_the_run_go_on(tmp_path: Path, repo: Path) -> None:
    report, store, shown, _ = gated(tmp_path, repo, [PlanDecision("approve")])
    assert report.status == "done", report.steps
    assert shown == ["agy plan"]
    assert report.steps[0].detail.startswith("approved;")
    assert store.meta(report.run_id or 0)["plan.approved"] == "1"
    store.close()


def test_a_revision_replans_with_the_users_note(tmp_path: Path, repo: Path) -> None:
    answers = [PlanDecision("revise", "also cover f() with a test"), PlanDecision("approve")]
    report, store, shown, _ = gated(tmp_path, repo, answers)
    assert report.status == "done", report.steps
    assert len(shown) == 2
    planners = [a for a in store.attempts(report.run_id or 0) if a.role == "planner"]
    assert len(planners) == 2
    log = (Path(report.worktree or "") / "prompts.log").read_text(encoding="utf-8")
    assert "BEGIN-DATA PREVIOUS-PLAN" in log
    assert "asks for changes:\nalso cover f() with a test" in log
    assert store.meta(report.run_id or 0)["plan.revision.1"] == "also cover f() with a test"
    store.close()


def test_a_cancelled_plan_edits_nothing(tmp_path: Path, repo: Path) -> None:
    report, store, _, _ = gated(tmp_path, repo, [PlanDecision("cancel")])
    assert report.status == "failed"
    assert report.commit is None and report.plan is None
    assert [(s.kind, s.status) for s in report.steps] == [("plan", "failed")]
    assert report.steps[0].detail == "plan rejected by the user"
    assert {a.role for a in store.attempts(report.run_id or 0)} == {"planner"}
    store.close()


def test_a_revision_needs_a_note(tmp_path: Path, repo: Path) -> None:
    report, store, _, _ = gated(tmp_path, repo, [PlanDecision("revise", "  ")])
    assert report.status == "failed"
    assert "needs a note" in report.steps[0].detail
    store.close()


def test_endless_revisions_give_up(tmp_path: Path, repo: Path) -> None:
    from orchestra.modes.run import MAX_PLAN_REVISIONS

    answers = [PlanDecision("revise", "again")] * (MAX_PLAN_REVISIONS + 1)
    report, store, shown, _ = gated(tmp_path, repo, list(answers))
    assert report.status == "failed"
    assert len(shown) == MAX_PLAN_REVISIONS + 1
    assert f"after {MAX_PLAN_REVISIONS} revisions" in report.steps[0].detail
    store.close()


def test_a_note_before_a_repair_round_reaches_the_worker(tmp_path: Path, repo: Path) -> None:
    report, store, _, asked = gated(
        tmp_path, repo, [PlanDecision("approve")], worker="buggy", notes=["f must return 2"]
    )
    assert report.status == "done", report.notes
    assert asked == [(1, 2)]
    log = (Path(report.worktree or "") / "prompts.log").read_text(encoding="utf-8")
    assert "Note from the user for this round:\nf must return 2" in log
    assert store.meta(report.run_id or 0)["repair.note.1"] == "f must return 2"
    store.close()


def test_resume_does_not_ask_again_for_an_approved_plan(tmp_path: Path, repo: Path) -> None:
    report, store, shown, _ = gated(
        tmp_path, repo, [PlanDecision("approve")], worker="quota-on-turn"
    )
    assert report.status == "failed" and shown == ["agy plan"]
    providers = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}

    def never(_plan: Any) -> PlanDecision:
        raise AssertionError("the approved plan was asked again")

    engine = RunEngine(settings(tmp_path), providers, store, approve_plan=never)
    resumed = asyncio.run(engine.resume(report.run_id or 0))
    assert resumed.status == "done"
    store.close()


def test_cli_plan_prompt(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from orchestra import cli
    from orchestra.schemas import Plan, PlanStep

    plan = Plan(
        summary="make f return 2",
        steps=[PlanStep(title="edit f", files=["app.py"], details="return 2")],
        tests=["test_f"],
        risks=["none"],
    )

    class Tty:
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(sys, "stdin", Tty())
    replies = iter(["what?", "e", "", "e", "add a test", "д"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(replies))
    assert cli._ask_plan(plan) == PlanDecision("revise", "add a test")
    assert cli._ask_plan(plan) == PlanDecision("approve")
    err = capsys.readouterr().err
    assert "1. edit f (app.py)" in err and "test_f" in err and "none" in err
    monkeypatch.setattr("builtins.input", lambda _prompt="": "n")
    assert cli._ask_plan(plan) == PlanDecision("cancel")
    monkeypatch.setattr("builtins.input", lambda _prompt="": " keep it small ")
    assert cli._ask_repair_note(1, 2) == "keep it small"

    class Pipe:
        def isatty(self) -> bool:
            return False

    monkeypatch.setattr(sys, "stdin", Pipe())
    assert cli._ask_plan(plan) == PlanDecision("cancel")
    assert cli._ask_repair_note(1, 2) == ""


def test_cli_approve_plan_checks(capsys: pytest.CaptureFixture[str]) -> None:
    from orchestra import cli
    from orchestra.application import runs as app_runs

    hooks = cli._hooks(argparse.Namespace(approve_plan=False, confirm=False), print)
    assert hooks.approve_plan is None and hooks.repair_note is None and hooks.confirm is None
    hooks = cli._hooks(argparse.Namespace(approve_plan=True, confirm=True), print)
    assert hooks.approve_plan is cli._ask_plan and hooks.repair_note is cli._ask_repair_note
    assert hooks.confirm is cli._ask_yes
    with pytest.raises(OrchestraError, match="needs a mode with a plan step"):
        app_runs.check_plan_step(Settings(), "fix")
    app_runs.check_plan_step(Settings(), "auto")
    assert main(["run", "--approve-plan", "--task", "a", "--task", "b"]) != 0
    assert "--approve-plan works with one task" in capsys.readouterr().err
    assert main(["run", "--approve-plan", "--mode", "docs", "write docs"]) != 0
    assert "needs a mode with a plan step" in capsys.readouterr().err


def test_plan_gate_shows_no_terminal_escapes() -> None:
    from orchestra import cli
    from orchestra.schemas import Plan, PlanStep

    evil = "\x1b[2K\r\x1b[1Aok\u202e\x07"
    plan = Plan(
        summary=f"fix f{evil}",
        steps=[
            PlanStep(
                title=f"edit{evil}",
                files=[f"app{evil}.py"],
                details="\n".join(f"line {n}{evil}" for n in range(30)),
            )
        ],
        tests=[evil],
        risks=[evil],
    )
    shown = "\n".join(cli._render_plan(plan))
    assert not any(ch in shown for ch in "\x1b\r\x07\u202e")
    assert shown.count("line ") == 30, "the gate shows the whole plan, nothing hidden"
    assert "x" * 5000 in "\n".join(
        cli._render_plan(plan.model_copy(update={"summary": "x" * 5000}))
    )


def test_resume_checks_again_before_it_commits(tmp_path: Path, repo: Path) -> None:
    # audit R1: the first process stopped after its repair rounds with failing tests
    report, store = run(tmp_path, repo, "auto", worker="stubborn", max_fixes=1, handoff=False)
    assert report.status == "failed"
    assert [s for _i, k, s, _d in store.steps(report.run_id or 0) if k == "verify"] == ["done"]
    providers = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    engine = RunEngine(settings(tmp_path, max_fixes=1), providers, store)
    resumed = asyncio.run(engine.resume(report.run_id or 0))
    assert resumed.verification is not None, "the checks ran again in this process"
    assert not resumed.verification.passed
    # its repair rounds are used up: it fails honestly instead of committing broken code
    assert resumed.status == "failed" and resumed.commit is None, resumed.notes
    assert git(repo, "log", "--oneline", resumed.branch or "").count("\n") == 0
    store.close()


def test_a_verification_that_cannot_run_stops_the_run(tmp_path: Path, repo: Path) -> None:
    # live smoke L3: the test runner was missing; in fix mode that passed for a reproduced bug
    missing = [sys.executable, "-m", "no_such_test_runner_xyz"]
    report, store = run(tmp_path, repo, "fix", commands=[missing])
    assert report.status == "failed"
    failed = [step for step in report.steps if step.status == "failed"]
    assert failed[0].kind == "expect-fail"
    assert "no_such_test_runner_xyz is not installed" in failed[0].detail
    assert not any(step.kind.startswith("repair") for step in report.steps)
    store.close()


def test_verify_result_names_a_missing_runner() -> None:
    from orchestra.workspace import VerifyResult

    broken = VerifyResult(False, "No module named pytest", ("C:/py/python.exe -m pytest -q",), 1)
    assert broken.broken == "pytest is not installed for C:/py/python.exe"
    failing = VerifyResult(False, "assert 1 == 2", ("python -m pytest",), 1)
    assert failing.broken is None
    assert VerifyResult(True, "No module named pytest", ("python -m pytest",)).broken is None
