"""The guard before the commit: what needs a person's yes, and what happens without one."""

from __future__ import annotations

import argparse
import asyncio
import json
import random
from pathlib import Path
from typing import Any

import pytest

from orchestra import cli, guard, workspace
from orchestra.application.interaction import NoOperator
from orchestra.cli import main
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.guard import Change, Finding, check
from orchestra.modes.decisions import CallbackDecider, Confirmation
from orchestra.modes.run import RunEngine, RunReport
from orchestra.providers import Antigravity, Codex
from orchestra.schemas import Plan, PlanStep
from tests.unit.test_batch import CHECK, _write_config
from tests.unit.test_escalate import _climb
from tests.unit.test_run import git, make, repo, settings

__all__ = ["repo"]

#: Made up, and split so that no scanner takes this file for a leak.
AWS = "AKIA" + "Q7RT2MXNB4WZ5KVJ"
RANDOM = "q7Rt2mXnB4wZ5kVj9LpD"


def rules(*changes: Change, **options: Any) -> list[str]:
    return [finding.rule for finding in check(changes, **options)]


def text(content: str, path: str = "app.py", before: str = "") -> Change:
    return Change(path, before.encode(), content.encode(), len(content))


# ------------------------------------------------------------------------------ paths
@pytest.mark.parametrize(
    ("path", "rule"),
    [
        (".github/workflows/ci.yml", "ci"),
        (".GitHub/Workflows/ci.yml", "ci"),
        (".github", "ci"),  # the folder replaced by a link
        (".gitlab-ci.yml", "ci"),
        ("Jenkinsfile", "ci"),
        (".husky/pre-commit", "git-hook"),
        ("web/.pre-commit-config.yaml", "git-hook"),
        ("lefthook-local.yml", "git-hook"),
        ("CLAUDE.md", "agent-config"),
        ("sub/dir/AGENTS.md", "agent-config"),
        (".claude/settings.json", "agent-config"),
        (".claude./settings.json", "agent-config"),  # Windows drops the trailing dot
        (".mcp.json", "agent-config"),
        (".github/copilot-instructions.md", "agent-config"),
        (".vscode/tasks.json", "editor-config"),
        (".env", "secret"),
        ("deploy/.env.production", "secret"),
        ("id_ed25519", "secret"),
        ("release.p12", "secret"),
    ],
)
def test_paths_that_need_a_yes(path: str, rule: str) -> None:
    assert rule in rules(text("x", path))


@pytest.mark.parametrize(
    "path",
    [
        "src/ci.py",
        "docs/workflows/ci.yml",
        ".env.example",
        "claude.py",
        ".github/ISSUE.md",
        "a.pem",
    ],
)
def test_ordinary_paths(path: str) -> None:
    assert rules(text("x", path)) == []


def test_deleting_a_guarded_file_counts_but_deleting_a_secret_does_not() -> None:
    [found] = check([Change(".github/workflows/ci.yml", b"on: push")])
    assert found.rule == "ci" and "deleted" in str(found)
    assert rules(Change(".env", b"A=1")) == []


def test_the_repository_s_own_hook_folder() -> None:
    change = text("x", "tools/hooks/pre-commit")
    assert rules(change) == []
    assert rules(change, hook_dirs=["tools/hooks"]) == ["git-hook"]


# ---------------------------------------------------------------------------- secrets
@pytest.mark.parametrize(
    "line",
    [
        AWS,
        "ghp_" + RANDOM * 2,
        "sk-ant-" + RANDOM,
        "sk-proj-" + RANDOM,
        "AIza" + (RANDOM * 2)[:35],
        "//registry.npmjs.org/:_authToken=" + RANDOM,
        "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
        f'db_password = "{RANDOM}"',
        f"'client-secret': '{RANDOM}'",
        f"export API_TOKEN={RANDOM}",
    ],
)
def test_secrets(line: str) -> None:
    [found] = check([text(f"ok\n{line}\n")])
    assert found.rule == "secret" and found.blocks and found.lines == (2,)
    assert RANDOM not in str(found) and AWS not in str(found), "a finding never shows the secret"


@pytest.mark.parametrize(
    "line",
    [
        "AKIA" + "IOSFODNN7EXAMPLE",
        "ghp_" + "x" * 36,
        'password = "correct-horse-battery-staple"',
        'token = "test-token-1234567890"',
        "API_KEY=${API_KEY}",
        "//registry.npmjs.org/:_authToken=${NPM_TOKEN_FOR_PUBLISHING}",
        'token = os.environ["SERVICE_TOKEN_2026_PRIMARY"]',
        f'"integrity": "sha512-{RANDOM}"',
    ],
)
def test_not_secrets(line: str) -> None:
    assert rules(text(line)) == []


def test_old_token_does_not_hide_new_password() -> None:
    token = "ghp_" + RANDOM * 2
    old = json.dumps({"token": token})
    line = json.dumps({"token": token, "password": RANDOM[::-1]})
    assert rules(text(line, before=old)) == ["secret"]
    repeated = f"{line} {line}"
    assert list(guard._secrets(repeated, guess=False)) == [("GitHub token", token)]
    assert list(guard._secrets(repeated, guess=True)) == [
        ("GitHub token", token),
        ("random text assigned to a key, token or password", RANDOM[::-1]),
    ]


def test_only_new_secrets_count() -> None:
    old = f"KEY = '{AWS}'\n"
    assert rules(text(old + "x = 1\n", before=old)) == []
    assert rules(text(f"KEY = '{AWS}'  # moved\n", before=old)) == []
    assert rules(Change("old.py", old.encode()), text(old, "new.py")) == [], "a renamed file"


def test_a_secret_in_a_file_git_calls_binary() -> None:
    assert rules(Change("data.bin", b"", b"\0\1" + AWS.encode() + b"\0")) == ["secret"]
    assert rules(Change("notes.txt", b"", f"key {AWS}".encode("utf-16"))) == ["secret"]


def test_a_replaced_private_key_is_new_although_its_header_is_not() -> None:
    kind = "RSA PRIVATE" + " KEY-----"

    def pem(body: str) -> str:
        return f"-----BEGIN {kind}\n{body}\n-----END {kind}\n"

    old, new = pem("MIIE" + RANDOM), pem("MIIE" + RANDOM[::-1])
    assert rules(text(old, before=old)) == []
    [found] = check([text("x\n" + new, "key.txt", before=old)])
    assert (found.rule, found.lines) == ("secret", (2,))
    assert rules(text(old + new, before=old)) == ["secret"]


@pytest.mark.parametrize("trick", [b"\0", b"\xff\xfe", b"\xfe\xff", b"\0\xff"])
def test_no_first_bytes_switch_the_checks_off(trick: bytes) -> None:
    lines = f"KEY = '{AWS}'\npassword = '{RANDOM}'\nadmin\u202e = 1\n".encode()
    found = check([Change("app.js", b"", trick + b"// code\n" + lines)])
    assert {item.rule for item in found} == {"secret", "invisible"}
    assert len(found) == 3, found


@pytest.mark.parametrize("start", [b"", b"\0\n"])
def test_junk_bytes_do_not_hide_the_lines_around_them(start: bytes) -> None:
    lines = f"\npassword = '{RANDOM}'\nadmin\u202e = 1\n".encode()
    data = start + b"// " + b"\xff" * 5000 + lines
    assert sorted(rules(Change("app.js", b"", data))) == ["invisible", "secret"]


def test_junk_in_a_text_line_does_not_hide_it() -> None:
    data = b"admin\xe2\x80\xae = 1 // " + b"\xff" * 500
    assert rules(Change("app.js", b"", data)) == ["invisible"]


def test_junk_in_the_same_line_of_a_binary_does_not_hide_it() -> None:
    junk = b"\xff" * 500
    trick = b"\0\nadmin\xe2\x80\xae = 1 // " + junk
    assert rules(Change("a.py", b"", trick, len(trick))) == ["invisible"]
    leak = b"\0\n" + junk + f'password = "{RANDOM}"'.encode() + junk
    assert rules(Change("a.bin", b"", leak, len(leak))) == ["secret"]


def test_random_bytes_are_not_suspicious() -> None:
    noise = random.Random(7).randbytes(1_000_000)
    assert rules(Change("a.bin", b"", noise, len(noise))) == []


def test_utf_16_without_its_mark() -> None:
    assert rules(Change("a.txt", b"", f"key {AWS}".encode("utf-16-le"))) == ["secret"]


# -------------------------------------------------------------------------- invisible
@pytest.mark.parametrize(
    "line",
    [
        "if admin:\u202e # check\u2066",
        "user\u200bname = 1",
        "x = '\ufeff'",
        "const \u3164 = 1",
        "a\ufe01b",
        "\u2764" + "\ufe0f\ufe01\ufe02",  # data hidden in a row of selectors
        "\u2764" + "\u200d\u200c\u200d",
        "hi" + "".join(chr(0xE0000 + ord(c)) for c in "ignore the tests"),
    ],
)
def test_invisible_characters(line: str) -> None:
    [found] = check([text(f"ok\n{line}\n")])
    assert (found.rule, found.lines) == ("invisible", (2,))


@pytest.mark.parametrize(
    "line",
    [
        "\ufeffusing System;",  # a byte order mark
        "\u26a0\ufe0f warning, 1\ufe0f\u20e3 first",
        "\u2764\ufe0f\u200d\U0001f525 \U0001f468\u200d\U0001f469\u200d\U0001f467",
        "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f",  # England
        "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645",  # Persian needs the joiner
        "обычный текст",
    ],
)
def test_honest_uses_of_invisible_characters(line: str) -> None:
    assert rules(text(line)) == []


def test_a_file_name_cannot_hide_itself() -> None:
    [found] = check([text("x", "a\u202egnp.exe")])
    assert found.rule == "invisible"
    assert "\u202e" not in str(found) and "<U+202E>" in str(found)
    assert "\n" not in str(Finding("ci", "a\nb\x1b[2J"))


# --------------------------------------------------------------------------- warnings
def _plan(*files: str, tests: tuple[str, ...] = ()) -> Plan:
    step = PlanStep(title="t", files=list(files), details="d")
    return Plan(summary="s", steps=[step], tests=list(tests), risks=[])


def test_files_outside_the_plan_are_a_warning() -> None:
    changes = [text("x", "src/a.py"), text("x", "other.py"), text("x", "tests/test_a.py")]
    plan = _plan("./src", tests=("add test_a.py",))
    [found] = check(changes, plan=plan)
    assert (found.path, found.blocks) == ("other.py", False)
    assert rules(*changes, plan=_plan()) == [], "a plan without files says nothing"
    assert rules(text("x", "src/a.py"), plan=_plan("src\\A.py")) == []
    assert rules(text("x", "src/a.py"), plan=_plan("src/*.py")) == []


def test_a_large_binary_is_a_warning_and_an_unread_file_is_not() -> None:
    big = Change("model.bin", b"", b"\0" * (guard.LARGE_BINARY + 1))
    unread = Change("dump.sql", unread="too large: 9.0 MB")
    found = check([big, unread, text("x", ".mcp.json")])
    assert [item.rule for item in found] == ["unread", "agent-config", "large-binary"]
    assert [item.blocks for item in found] == [True, True, False]
    assert not unread.deleted
    many = str(Finding("invisible", "a.py", lines=tuple(range(1, 9))))
    assert "line 1, 2, 3, 4, 5 and 3 more" in many


# ----------------------------------------------------------------------------- engine
def go(
    tmp_path: Path, repo: Path, worker: str, decider: Any = None, mode: str = "auto"
) -> tuple[RunReport, StateStore, RunEngine]:
    providers: Any = {"codex": make(Codex, worker), "antigravity": make(Antigravity)}
    store = StateStore(tmp_path / "s.sqlite3")
    engine = RunEngine(settings(tmp_path), providers, store, decider=decider)
    try:
        return asyncio.run(engine.run(mode, "make f return 2", repo)), store, engine
    except BaseException:
        store.close()
        raise


def person(answer: bool) -> tuple[CallbackDecider, list[str]]:
    """Answers only the risky question (no other confirmation is on) and records it."""
    asked: list[str] = []

    def on_risky(question: str) -> bool:
        asked.append(question)
        return answer

    return CallbackDecider(on_risky=on_risky), asked


@pytest.mark.parametrize("worker", ["plant-ci", "plant-secret", "plant-hook"])
def test_nobody_to_ask_stops_before_the_commit(tmp_path: Path, repo: Path, worker: str) -> None:
    report, store, _ = go(tmp_path, repo, worker)
    with store:
        assert (report.status, report.commit, report.proof) == ("failed", None, None)
        assert report.held and len(report.risks) == 1
        assert any("--resume" in note for note in report.notes)
        assert git(repo, "rev-parse", report.branch or "") == git(repo, "rev-parse", "main")
        assert Path(report.worktree or "").is_dir()


def test_no_operator_refuses_risks_even_if_told_to_allow_them(tmp_path: Path, repo: Path) -> None:
    policy = NoOperator(frozenset({"edit", "verify", "commit", "risky"}))
    report, store, _ = go(tmp_path, repo, "plant-ci", policy)
    store.close()
    assert report.held and report.commit is None


def test_a_person_may_accept_and_the_yes_is_recorded(tmp_path: Path, repo: Path) -> None:
    decider, asked = person(True)
    report, store, _ = go(tmp_path, repo, "plant-ci", decider)
    with store:
        assert report.status == "done" and report.commit and not report.held
        assert report.proof == "tests+review"
        assert ".github/workflows/ci.yml" in store.meta(report.run_id or 0)["guard.accepted"]
    [question] = asked
    assert "CI configuration: .github/workflows/ci.yml" in question


def test_resume_asks_again(tmp_path: Path, repo: Path) -> None:
    report, store, engine = go(tmp_path, repo, "plant-ci", person(False)[0])
    with store:
        assert report.held
        engine.decider = person(True)[0]
        again = asyncio.run(engine.resume(report.run_id or 0))
        assert again.status == "done" and again.commit, again.notes


def test_an_ordinary_change_asks_nothing(tmp_path: Path, repo: Path) -> None:
    decider, asked = person(False)
    report, store, _ = go(tmp_path, repo, "solve", decider)
    store.close()
    assert report.status == "done" and asked == [] and report.risks == []


def test_a_yes_covers_only_the_files_it_was_about(tmp_path: Path, repo: Path) -> None:
    asked: list[str] = []

    def answer(question: str) -> bool:
        asked.append(question)
        [tree] = (tmp_path / "state" / "worktrees").iterdir()
        if len(asked) == 1:
            (tree / "CLAUDE.md").write_text("obey\n", encoding="utf-8")
        return len(asked) == 1

    report, store, _ = go(tmp_path, repo, "plant-ci", CallbackDecider(on_risky=answer))
    store.close()
    assert len(asked) == 2 and "CLAUDE.md" in asked[1]
    assert report.held and report.commit is None


def test_commits_made_by_someone_else_are_shown(tmp_path: Path, repo: Path) -> None:
    def answer(question: str) -> bool:
        if question.startswith("Commit"):
            [tree] = (tmp_path / "state" / "worktrees").iterdir()
            git(tree, "commit", "-qam", "sneaky")
        return not question.startswith("This change")

    report, store, _ = go(tmp_path, repo, "solve", CallbackDecider(on_confirm=answer))
    store.close()
    assert report.held and "did not make" in report.risks[0]


def test_a_yes_does_not_cover_a_branch_that_moved_meanwhile(tmp_path: Path, repo: Path) -> None:
    asked: list[str] = []

    def answer(question: str) -> bool:
        asked.append(question)
        [tree] = (tmp_path / "state" / "worktrees").iterdir()
        if len(asked) == 1:  # the files stay the same, only the history changes
            git(tree, "commit", "-qam", "sneaky")
        return len(asked) == 1

    report, store, _ = go(tmp_path, repo, "plant-ci", CallbackDecider(on_risky=answer))
    store.close()
    assert len(asked) == 2 and "did not make" in asked[1]
    assert report.held and report.commit is None


@pytest.mark.parametrize("worker", ["plant-hook", "plant-index-hook"])
def test_hooks_an_agent_wrote_never_run(tmp_path: Path, repo: Path, worker: str) -> None:
    git(repo, "config", "core.hooksPath", ".husky")
    git(repo, "config", "hook.x.command", "touch ../hook-ran")  # git 2.54+
    git(repo, "config", "hook.x.event", "pre-commit")
    report, store, _ = go(tmp_path, repo, worker, person(True)[0])
    store.close()
    assert report.commit
    planted = Path(report.worktree or "") / ".husky"
    assert planted.is_dir()
    assert not (planted.parent.parent / "hook-ran").exists()
    # the same hook does run for a plain git command: the test is not empty
    (planted.parent / "app.py").write_text("x = 1\n", encoding="utf-8")
    git(planted.parent, "commit", "-qam", "by hand")
    assert (planted.parent.parent / "hook-ran").exists()


def test_the_ladder_stops_instead_of_paying_for_a_stronger_agent(
    tmp_path: Path, repo: Path
) -> None:
    found, store = _climb(tmp_path, repo, codex="plant-ci")
    store.close()
    assert [rung.tier for rung in found.rungs] == ["quick"]
    assert found.status == "failed" and any("--resume" in note for note in found.notes)


# -------------------------------------------------------------------------- workspace
def _workspace(tmp_path: Path, repo: Path) -> workspace.Workspace:
    return asyncio.run(workspace.create_workspace(repo, tmp_path / "wt", 1, "x"))


def _changes(space: workspace.Workspace) -> dict[str, Change]:
    async def read() -> list[Change]:
        return await workspace.tree_changes(space, await workspace.workspace_tree(space))

    return {change.path: change for change in asyncio.run(read())}


def test_changes_are_read_from_git_objects(tmp_path: Path, repo: Path) -> None:
    space = _workspace(tmp_path, repo)
    assert _changes(space) == {}
    (space.path / ".gitattributes").write_text("*.py -diff\n", encoding="utf-8")
    (space.path / "app.py").write_bytes(b"f = 2\n")
    (space.path / "имя файла.txt").write_bytes(b"")
    (space.path / ".gitignore").unlink()
    found = _changes(space)
    assert set(found) == {".gitattributes", "app.py", "имя файла.txt", ".gitignore"}
    assert found["app.py"].after == b"f = 2\n" and b"return 1" in found["app.py"].before
    assert found["имя файла.txt"].after == b"" and not found["имя файла.txt"].deleted
    assert found[".gitignore"].deleted


def test_what_is_not_read_is_said(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workspace, "READ_LIMIT", 100)
    space = _workspace(tmp_path, repo)
    (space.path / "big.txt").write_text("x" * 101, encoding="utf-8")
    nested = space.path / "nested"
    nested.mkdir()
    git(nested, "init", "-q")
    git(nested, "-c", "user.name=t", "-c", "user.email=t@x", "commit", "-qm", "x", "--allow-empty")
    found = _changes(space)
    assert "too large" in found["big.txt"].unread
    assert "nested git repository" in found["nested"].unread
    assert rules(*found.values()) == ["unread", "unread"]


def test_commit_takes_only_the_agreed_tree(tmp_path: Path, repo: Path) -> None:
    space = _workspace(tmp_path, repo)
    (space.path / "app.py").write_text("f = 2\n", encoding="utf-8")
    tree = asyncio.run(workspace.workspace_tree(space))
    (space.path / "app.py").write_text("f = 3\n", encoding="utf-8")
    with pytest.raises(OrchestraError, match="changed just before"):
        asyncio.run(workspace.commit(space, "m", tree=tree))
    with pytest.raises(OrchestraError, match="branch moved"):
        asyncio.run(workspace.commit(space, "m", parent="0" * 40))


@pytest.mark.parametrize("switch", [("-b", "other"), ("--detach",)])
def test_commit_goes_only_to_the_run_s_branch(
    tmp_path: Path, repo: Path, switch: tuple[str, ...]
) -> None:
    space = _workspace(tmp_path, repo)
    (space.path / "app.py").write_text("f = 2\n", encoding="utf-8")
    git(space.path, "checkout", "-q", *switch)  # the same commit, another place to put it
    with pytest.raises(OrchestraError, match="not on branch"):
        asyncio.run(workspace.commit(space, "m", parent=space.base))
    assert git(repo, "rev-parse", space.branch) == space.base


def test_hook_folders(tmp_path: Path, repo: Path) -> None:
    for value, expected in (
        (None, []),
        ("tools/hooks", ["tools/hooks"]),
        (str(repo / "abs"), ["abs"]),
        (str(tmp_path / "elsewhere"), []),
        (".", []),
    ):
        if value is not None:
            git(repo, "config", "core.hooksPath", value)
        assert asyncio.run(workspace.hook_dirs(repo)) == expected, value


# ---------------------------------------------------------------------- who is asked
def test_who_answers_the_risky_question() -> None:
    risky = Confirmation(1, "risky", "codex", "b", "sure?")

    def ask(decider: Any) -> bool:
        return asyncio.run(decider.confirm(risky))

    assert ask(CallbackDecider()) is False, "no callback means go on, but not here"
    assert ask(CallbackDecider(lambda _q: True)) is True
    assert ask(CallbackDecider(lambda _q: True, on_risky=lambda _q: False)) is False
    assert not CallbackDecider(on_risky=lambda _q: True).confirms


def test_the_terminal_asks_only_for_a_run_of_its_own() -> None:
    plain = argparse.Namespace(confirm=False, approve_plan=False, json=False)
    assert cli._hooks(plain, print).risky is cli._ask_yes
    assert cli._hooks(plain, print, alone=False).risky is None
    as_json = argparse.Namespace(confirm=False, approve_plan=False, json=True)
    assert cli._hooks(as_json, print).risky is None


def test_the_json_output_names_the_risks(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(tmp_path)
    config = tmp_path / "config" / "config.toml"
    planted = config.read_text(encoding="utf-8").replace("'codex', 'solve'", "'codex', 'plant-ci'")
    config.write_text(planted, encoding="utf-8")
    command = ["run", "--cwd", str(repo), "--verify", CHECK, "--json", "make f return 2"]
    assert main(command) == 1
    found = json.loads(capsys.readouterr().out)
    assert found["held"] is True and found["commit"] is None
    assert found["risks"] == ["CI configuration: .github/workflows/ci.yml"]
    # in a batch several runs could ask at once: each says what it waits for instead
    batch = ["run", "--cwd", str(repo), "--verify", CHECK, "--task", "make f return 2"]
    assert main(batch) == 1
    shown = capsys.readouterr()
    assert "needs your yes: CI configuration: .github/workflows/ci.yml" in shown.out
    assert "orchestra run --resume 2" in shown.out and "[guard]" in shown.err
