"""The user's profile of a project: what a fresh worktree needs besides git (step 17.4)."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from orchestra import originals, project
from orchestra.checks import Check
from orchestra.cli import main
from orchestra.core.config import ConfigError, Settings, load_config, user_only_keys
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.guard import Change
from orchestra.modes.run import RunEngine, RunReport
from orchestra.providers import Antigravity, Codex
from orchestra.workspace import Workspace, tree_entries, verify, workspace_tree
from tests.unit.test_run import git, make, repo, settings

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

__all__ = ["repo"]  # the fixture

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
#: Needs what ``setup`` and ``copy`` bring.
NEEDS_BOTH = (
    "import pathlib\n\nimport app\n\ndef test_f():\n"
    "    assert pathlib.Path('installed/pkg.txt').is_file()\n"
    "    assert pathlib.Path('.env').read_text() == 'MODE=test'\n"
    "    assert app.f() == 2\n"
)
#: What ``npm ci`` does, without npm: it logs every start next to the repository.
INSTALL = (
    "import pathlib, sys; log = pathlib.Path(sys.argv[1]); "
    "log.open('a').write('x'); root = pathlib.Path('installed'); root.mkdir(exist_ok=True); "
    "(root / 'pkg.txt').write_text('1')"
)


def commit(repo: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "files")


def profile(tmp_path: Path, repo: Path, **table: Any) -> Settings:
    base = settings(tmp_path, commands=[]).model_dump(mode="json", exclude={"projects"})
    base["verify"]["commands"] = []
    return Settings.model_validate({**base, "projects": {repo.as_posix(): table}})


def go(
    tmp_path: Path, repo: Path, config: Settings, *, worker: str = "solve", mode: str = "auto"
) -> tuple[RunReport, list[str]]:
    providers: Any = {"codex": make(Codex, worker), "antigravity": make(Antigravity)}
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(config, providers, store)
        report = asyncio.run(engine.run(mode, "make f return 2", repo, handoff=False))
        return report, [a.role for a in store.attempts(report.run_id or 0)]


def test_a_worktree_gets_what_the_checks_need(tmp_path: Path, repo: Path) -> None:
    commit(repo, {".gitignore": "prompts.log\n.env\ninstalled/\n", "test_app.py": NEEDS_BOTH})
    (repo / ".env").write_text("MODE=test", encoding="utf-8")
    log = tmp_path / "installs"
    install = [sys.executable, "-c", INSTALL, str(log)]
    config = profile(tmp_path, repo, commands=[PYTEST], setup=[install], copy=[".env"])
    report, _ = go(tmp_path, repo, config)
    assert report.status == "done", (report.steps, report.notes)
    assert report.proof == "tests+review"
    assert git(repo, "show", "--name-only", "--format=", report.branch or "") == "app.py"
    assert len(log.read_text()) >= 3, "the clean copies are prepared too"


def test_without_a_profile_the_same_project_is_red(tmp_path: Path, repo: Path) -> None:
    commit(repo, {".gitignore": "prompts.log\n.env\ninstalled/\n", "test_app.py": NEEDS_BOTH})
    report, _ = go(tmp_path, repo, profile(tmp_path, tmp_path / "another", commands=[PYTEST]))
    assert report.proof != "tests+review"


def test_checks_run_in_their_own_folder(tmp_path: Path, repo: Path) -> None:
    code = "import app\n\ndef test_f():\n    assert app.f() == 2\n"
    commit(repo, {"web/app.py": "def f():\n    return 2\n", "web/tests/test_app.py": code})
    result = asyncio.run(verify(repo, [Check(tuple(PYTEST), "web")], timeout_s=60))
    assert result.proven, result.log
    assert result.commands[0].endswith("(in web)")
    commit(repo, {"web/app.py": "def f():\n    return 1\n"})
    red = asyncio.run(verify(repo, [Check(tuple(PYTEST), "web")], timeout_s=60))
    assert [failure.file for failure in red.failures] == ["web/tests/test_app.py"]
    gone = asyncio.run(verify(repo, [Check(tuple(PYTEST), "nowhere")], timeout_s=60))
    assert not gone.passed and "no such folder" in gone.log


@pytest.mark.parametrize("name", [".env", "local [1]/ключи", "данные/"])
def test_names_of_files_to_leave_out(repo: Path, name: str) -> None:
    for extra in ("other.txt", f"{name}a.txt" if name.endswith("/") else name):
        (repo / extra).parent.mkdir(parents=True, exist_ok=True)
        (repo / extra).write_text("x", encoding="utf-8")
    base = git(repo, "rev-parse", "HEAD")
    for ignored in (name.replace("[", "\\["), "nothing"):
        (repo / ".gitignore").write_text(f"{ignored}\n", encoding="utf-8")
        space = Workspace(repo, repo, "main", base, repo / ".git", private=(name.rstrip("/"),))
        entries = asyncio.run(tree_entries(space, asyncio.run(workspace_tree(space))))
        assert sorted(entries) == [".gitignore", "app.py", "other.txt"], ignored


def test_a_copied_file_never_gets_into_a_commit(tmp_path: Path, repo: Path) -> None:
    # the worker replaces .gitignore, so git would take the file
    commit(repo, {".gitignore": "prompts.log\n.env\n"})
    (repo / ".env").write_text("PASSWORD=simple", encoding="utf-8")
    config = profile(tmp_path, repo, commands=[[sys.executable, "-c", ""]], copy=[".env"])
    report, _ = go(tmp_path, repo, config, worker="ignored-module")
    worktree = Path(report.worktree or "")
    assert (worktree / ".env").is_file()
    assert ".env" not in (worktree / ".gitignore").read_text(encoding="utf-8")
    assert report.commit, report.notes
    assert ".env" not in git(repo, "show", "--name-only", "--format=", report.branch or "").split()


@pytest.mark.parametrize(
    ("table", "why"),
    [
        ({"copy": ["missing.env"]}, "does not exist"),
        ({"copy": ["app.py"]}, "git records app.py"),
        ({"setup": [[sys.executable, "-c", "raise SystemExit('no network')"]]}, "no network"),
        ({"setup": [[sys.executable, "-c", "open('lock.txt', 'w')"]]}, "lock.txt"),
    ],
)
def test_a_wrong_profile_stops_before_an_agent_is_asked(
    tmp_path: Path, repo: Path, table: dict[str, Any], why: str
) -> None:
    with pytest.raises(OrchestraError, match=why):
        go(tmp_path, repo, profile(tmp_path, repo, commands=[PYTEST], **table))
    with StateStore(tmp_path / "s.sqlite3") as store:
        [run] = store.list_runs()
        assert run.status == "failed" and not store.attempts(run.id)


def test_resume_after_the_profile_was_repaired(tmp_path: Path, repo: Path) -> None:
    commit(repo, {".gitignore": "prompts.log\n.env\n", "test_app.py": "def test_a(): pass\n"})
    broken = profile(tmp_path, repo, commands=[PYTEST], copy=[".env"])
    with pytest.raises(OrchestraError, match="does not exist"):
        go(tmp_path, repo, broken)
    (repo / ".env").write_text("MODE=test", encoding="utf-8")
    providers: Any = {"codex": make(Codex, "solve"), "antigravity": make(Antigravity)}
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(broken, providers, store)
        report = asyncio.run(engine.resume(store.list_runs()[0].id))
    assert report.status == "done", report.steps
    assert (Path(report.worktree or "") / ".env").is_file()


#: Installs what requirements.txt says; the checks need "two" there.
FROM_MANIFEST = (
    "import pathlib, sys; wanted = pathlib.Path('requirements.txt').read_text(); "
    "log = pathlib.Path(sys.argv[1]); log.open('a').write(wanted.strip() + ' '); "
    "wanted.strip() != 'bad' or sys.exit('no such package'); "
    "pathlib.Path('installed').write_text(wanted)"
)


def test_the_setup_runs_again_when_the_change_touches_its_manifest(
    tmp_path: Path, repo: Path
) -> None:
    test = (
        "import pathlib\n\ndef test_f():\n"
        "    assert 'two' in pathlib.Path('installed').read_text()\n"
    )
    commit(
        repo,
        {
            ".gitignore": "prompts.log\ninstalled\n",
            "requirements.txt": "one\n",
            "test_app.py": test,
        },
    )
    log = tmp_path / "installs"
    install = [sys.executable, "-c", FROM_MANIFEST, str(log)]
    config = profile(tmp_path, repo, commands=[PYTEST], setup=[install])
    report, roles = go(tmp_path, repo, config, worker="requirements")
    assert report.status == "done" and report.proof == "tests+review", (report.steps, report.notes)
    installs = log.read_text().split()
    assert installs[0] == "one" and "bad" in installs and installs[-1] == "two"
    assert roles.count("worker") == 2, "a setup that the change broke is repaired like a red test"


def test_a_dry_run_shows_the_profile(tmp_path: Path, repo: Path) -> None:
    config = profile(tmp_path, repo, commands=[PYTEST], setup=[["npm", "ci"]], copy=[".env"])
    with StateStore(tmp_path / "s.sqlite3") as store:
        providers: Any = {"codex": make(Codex), "antigravity": make(Antigravity)}
        report = asyncio.run(
            RunEngine(config, providers, store).run("auto", "x", repo, dry_run=True)
        )
    assert "setup of every worktree: npm ci" in report.notes
    assert "copied to every worktree: .env" in report.notes


def test_which_files_are_manifests() -> None:
    for path in ("package.json", "web/package-lock.json", "requirements-dev.txt", "uv.lock"):
        assert project.is_manifest(path), path
    for path in ("app.py", "package.json.md", "docs/requirements.md"):
        assert not project.is_manifest(path), path


def test_protected_files_are_part_of_the_checks() -> None:
    known = {"tools/check.js", "ci/run.sh", "app.js"}
    changes = [Change(name, b"old", b"new") for name in sorted(known)]
    npm = [["npm", "test"]]
    assert originals.find(changes, known, npm).paths == ()
    found = originals.find(changes, known, npm, protect=["tools/*.js", "ci"])
    assert found.paths == ("ci/run.sh", "tools/check.js")


def test_what_a_check_names_is_relative_to_its_folder() -> None:
    check = Check(("node", "tools/run.js"), "web")
    changes = [Change("web/tools/run.js", b"old", b"new"), Change("tools/run.js", b"old", b"new")]
    known = {change.path for change in changes}
    assert originals.find(changes, known, [check]).paths == ("web/tools/run.js",)
    planted = [Change("web/pytest.py", b"", b"x"), Change("api/pytest.py", b"", b"x")]
    found = originals.find(planted, set(), [Check(tuple(PYTEST), "web")])
    assert found.paths == ("web/pytest.py",) and found.shadows


# ---------------------------------------------------------------------- config
def user_file(tmp_path: Path, text: str) -> Path:
    folder = tmp_path / "config"
    folder.mkdir(exist_ok=True)
    (folder / "config.toml").write_text(text, encoding="utf-8")
    return folder


def test_a_profile_is_found_by_the_folder(tmp_path: Path) -> None:
    root = tmp_path / "Shop"
    root.mkdir()
    text = (
        f"[projects.{json.dumps(root.as_posix())}]\n"
        'commands = [["npm", "test"], { run = ["go", "test"], cwd = "api\\\\v1/" }]\n'
        'copy = ["./.env"]\n'
    )
    settings = load_config(cwd=tmp_path, config_dir=user_file(tmp_path, text)).settings
    found = settings.project(root)
    assert [(c.run, c.cwd) for c in found.commands] == [
        (("npm", "test"), ""),
        (("go", "test"), "api/v1"),
    ]
    assert found.files == (".env",)
    assert settings.project(tmp_path) == type(found)()
    if sys.platform == "win32":
        assert settings.project(Path(str(root).upper())) == found


def test_checks_from_the_command_line_win(tmp_path: Path) -> None:
    text = f"[projects.{json.dumps(tmp_path.as_posix())}]\n"
    text += 'commands = [["npm", "test"]]\ncopy = ["a"]\n'
    overrides = {"verify": {"commands": [["go", "test"]]}}
    folder = user_file(tmp_path, text)
    found = load_config(cwd=tmp_path, config_dir=folder, overrides=overrides).settings
    assert not found.project(tmp_path).commands and found.project(tmp_path).files == ("a",)


@pytest.mark.parametrize(
    "line",
    ['copy = ["../secret"]', 'copy = ["C:/secret"]', 'copy = ["/etc/passwd"]', "commands = [[]]"],
)
def test_paths_stay_in_the_project(tmp_path: Path, line: str) -> None:
    text = f"[projects.{json.dumps(tmp_path.as_posix())}]\n{line}\n"
    with pytest.raises(ConfigError):
        load_config(cwd=tmp_path, config_dir=user_file(tmp_path, text))


def test_a_repository_cannot_bring_a_profile(tmp_path: Path) -> None:
    assert user_only_keys({"projects": {}}) == ["projects"]
    (tmp_path / ".orchestra.toml").write_text('[projects."E:/x"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="projects"):
        load_config(cwd=tmp_path, config_dir=tmp_path / "config")
    with pytest.raises(ConfigError, match="full path"):
        load_config(cwd=tmp_path / "x", config_dir=user_file(tmp_path, "[projects.shop]\n"))


# --------------------------------------------------------------------- suggest
def test_a_suggestion_for_a_monorepo(tmp_path: Path, repo: Path) -> None:
    test = '{"scripts": {"test": "vitest"}}'
    commit(
        repo,
        {
            ".gitignore": ".env\nnode_modules/\n",
            "web/package.json": test,
            "web/package-lock.json": "{}",
            "web/sub/package.json": test,
            "api/pyproject.toml": "",
            "api/tests/test_a.py": "",
        },
    )
    (repo / "web" / ".env").write_text("X=1", encoding="utf-8")
    text = asyncio.run(project.suggest(repo))
    settings = load_config(cwd=repo, config_dir=user_file(tmp_path, text)).settings
    found = settings.project(repo)
    assert {command.cwd for command in found.commands} == {"web", "api"}
    assert [(command.run, command.cwd) for command in found.setup] == [(("npm", "ci"), "web")]
    assert found.files == ("web/.env",)


def test_a_suggestion_for_a_project_without_checks(tmp_path: Path, repo: Path) -> None:
    text = asyncio.run(project.suggest(repo))
    found = load_config(cwd=repo, config_dir=user_file(tmp_path, text)).settings.project(repo)
    assert not found.commands and not found.setup and not found.files


def test_init_shows_a_table_and_writes_nothing(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit(repo, {"pyproject.toml": ""})
    config_file = tmp_path / "config" / "config.toml"
    assert main(["init", "--project", str(repo)]) == 0
    shown = capsys.readouterr()
    assert shown.out.startswith("[projects.") and "pytest" in shown.out
    assert str(config_file) in shown.err and not config_file.exists()
    assert main(["init", "--project", str(tmp_path / "gone")]) == 2


@pytest.mark.skipif(sys.platform == "win32", reason="no such file rights on Windows")
def test_a_copy_is_for_its_owner_only(tmp_path: Path) -> None:
    repo, target = tmp_path / "repo", tmp_path / "w"
    (repo / "keys").mkdir(parents=True)
    target.mkdir()
    for name, mode in ((".env", 0o644), ("keys/a", 0o644), ("keys/run.sh", 0o755)):
        (repo / name).write_text("secret", encoding="utf-8")
        (repo / name).chmod(mode)
    space = Workspace(repo, target, "main", "x")
    for _again in range(2):
        project.bring(space, [".env", "keys"], target)
        modes = [(target / x).stat().st_mode & 0o777 for x in (".env", "keys/a", "keys/run.sh")]
        assert modes == [0o600, 0o600, 0o700]


def test_a_second_copy_replaces_the_first(tmp_path: Path) -> None:
    repo, target = tmp_path / "repo", tmp_path / "w"
    repo.mkdir()
    space = Workspace(repo, target, "main", "x")
    for text in ("long first text", "second"):
        (repo / ".env").write_text(text, encoding="utf-8")
        project.bring(space, [".env"], target)
        assert (target / ".env").read_text(encoding="utf-8") == text


def test_a_link_in_the_copy_does_not_reach_the_original(tmp_path: Path) -> None:
    """An interrupted run is prepared again: its folder may lead back to the user's files."""
    repo, target = tmp_path / "repo", tmp_path / "w"
    (repo / "local" / "sub").mkdir(parents=True)
    (repo / "local" / "sub" / "config").write_text("mine", encoding="utf-8")
    (target / "local").mkdir(parents=True)
    link = target / "local" / "sub"
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(repo / "local" / "sub"), str(link))
    else:
        link.symlink_to(repo / "local" / "sub", target_is_directory=True)
    with pytest.raises(OrchestraError, match="is a link"):
        project.bring(Workspace(repo, target, "main", "x"), ["local"], target)
    assert (repo / "local" / "sub" / "config").read_text(encoding="utf-8") == "mine"
