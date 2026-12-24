"""``orchestra report``: one file about a run, safe to paste into a pull request (plan 18.2)."""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

import pytest

from orchestra import evidence
from orchestra.application import passport
from orchestra.application.passport import Block, Heading, Paragraph, Points, Quoted
from orchestra.checks import Check
from orchestra.cli import main
from orchestra.core.state import StateStore
from orchestra.workspace import VerifyResult
from tests.unit.test_proof import go
from tests.unit.test_run import git, repo

__all__ = ["repo"]

PYTEST = [sys.executable, "-m", "pytest", "-q"]


def with_tests(repo: Path, text: str) -> None:
    (repo / "test_app.py").write_text(text, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "tests")


def markdown(store: StateStore, run_id: int | None) -> str:
    return passport.to_markdown(asyncio.run(passport.build(store, run_id or 0)))


def test_a_finished_run(tmp_path: Path, repo: Path) -> None:
    with_tests(repo, "import app\n\n\ndef test_f():\n    assert app.f() == 2\n")
    report, store = go(tmp_path, repo, commands=[PYTEST])
    with store:
        text = markdown(store, report.run_id)
    assert text.startswith(f"# Run {report.run_id}: result passport\n")
    assert "**✓ Checked by tests and by a critic of another vendor**" in text
    assert "```text\nmake f return 2\n```" in text
    assert "- worker: `codex:" in text and "- critic: `antigravity:" in text
    assert "Before the change: failed" in text and "`test_app.py::test_f`" in text
    assert "After the change: passed" in text
    assert "does not depend on any edit of older tests" in text
    assert ": approve" in text
    assert f"Commands: `{Path(sys.executable).name} -m pytest -q`" in text
    assert "1 file, +1 -1" in text and "`app.py` +1 -1" in text
    assert str(repo) not in text and str(tmp_path) not in text, "no folders of this machine"
    assert str(Path.home()) not in text


def test_a_locked_reproduction_is_named(tmp_path: Path, repo: Path) -> None:
    (repo / "pyproject.toml").write_text("", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "python")
    report, store = go(tmp_path, repo, "fix", worker="fix-ok", commands=[PYTEST])
    with store:
        text = markdown(store, report.run_id)
    assert "was locked before the fix" in text


def test_an_unfinished_run_claims_nothing(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo, worker="stubborn", max_fixes=0)
    with store:
        text = markdown(store, report.run_id)
    assert "**✗ Not finished: the run is failed**" in text
    assert "Nothing was committed" in text and "✓" not in text


def test_a_run_from_before_the_record(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo)
    with store:
        run_id = report.run_id or 0
        for broken in ("", "{", '{"after": 5}'):
            store.set_meta(run_id, evidence.META_KEY, broken)
            assert "kept no details" in markdown(store, run_id)
        git(repo, "worktree", "remove", "--force", report.worktree or "")
        git(repo, "branch", "-D", report.branch or "")
        store.set_meta(run_id, "commit", "0" * 40)
        assert "cannot be read any more" in markdown(store, run_id)


def test_the_contest_a_run_won(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo)
    with store:
        race = store.start_run("race:auto")
        for key, value in {
            "task": "make f return 2",
            "winner": str(report.run_id),
            "decided_by": "judge",
            "judge": "claude-code:opus",
            "reason": "smaller `change`",
        }.items():
            store.set_meta(race, key, value)
        store.finish_run(race, "done")
        store.set_meta(report.run_id or 0, "parent", str(race))
        alone, whole = markdown(store, report.run_id), markdown(store, race)
    for text in (alone, whole):
        assert f"✓ run {report.run_id}: `codex:" in text
        assert "`, done, proof: tests+review" in text
        assert "decided by a blind judge (`claude-code:opus`)" in text
        assert "Why: `` smaller `change` ``" in text
    assert whole.startswith(f"# Race {race}\n") and alone.startswith("# Run")


# ----------------------------------------------------------------- text from agents
HOSTILE = (
    "closes #1 @octocat <img src=x onerror=alert(1)> [x](javascript:1) ``` `` ` </pre>"
    "<script>alert(1)</script> \u202e\x1b[31m ghp_" + "a1B2" * 9
)


def test_hostile_text_stays_text() -> None:
    hide = passport._Hider.of({})
    quoted = hide(HOSTILE)
    parts = [Heading("T", 1), Paragraph(("a ", quoted)), Points(((quoted,),)), Block(quoted)]
    page, text = passport.to_html(parts), passport.to_markdown(parts)
    for out in (page, text):
        assert "\x1b" not in out and "\u202e" not in out and "ghp_" not in out
    shown = passport.to_markdown([Block(hide("a\u202eb"))])
    assert "a<U+202E>b" in shown, "without a secret in it an invisible character is named"
    assert "<script" not in page and "<img" not in page
    assert page.count("</pre>") == 1
    # outside of code there is nothing that GitHub would act on
    bare = re.sub(r"(?s)(`+)(?!`).*?(?<!`)\1(?!`)", "", text)
    assert "@octocat" not in bare and "#1" not in bare and "<img" not in bare, bare


def test_a_line_break_cannot_leave_a_list_or_a_fence() -> None:
    quoted = Quoted("one\n\n# Heading\n````\n@octocat")
    text = passport.to_markdown([Points(((quoted,),)), Block(quoted)])
    first, block = text.split("\n\n", 1)
    assert "\n" not in first
    assert block.startswith("`````text\n") and block.rstrip().endswith("`````")
    assert passport.to_markdown([Block(Quoted(""))]) == "```text\n—\n```\n"


@pytest.mark.parametrize("split", ["\x1b[0m", "\u200b", "\u202e", "\x00", "\x07"])
def test_a_split_token_is_not_put_together_again(split: str) -> None:
    token = "ghp_" + "a1B2" * 9
    quoted = passport._Hider.of({})(f"key {token[:9]}{split}{token[9:]} end")
    for parts in ([Points(((quoted,),))], [Block(quoted)]):
        for out in (passport.to_markdown(parts), passport.to_html(parts)):
            assert "a1B2a1B2" not in out and "end" in out


def test_folders_are_hidden_in_every_spelling() -> None:
    hide = passport._Hider.of({"repo": "E:/Work/My Shop", "worktree": r"E:\state\run-1"})
    text = r'E:\Work\My Shop\a.py e:/work/my shop/b.py "E:\\state\\run-1\\c" E:/Work/My Shop2'
    assert hide(text) == r'.\a.py ./b.py ".\\c" E:/Work/My Shop2'
    assert hide(str(Path.home() / "x")) == str(Path("~") / "x")


def test_a_command_line_shows_no_password_and_no_folder() -> None:
    hide = passport._Hider.of({"repo": "E:/Work/Shop"})
    for text, shown in (
        ("tool --password hunter2 -q", "tool --password [removed] -q"),
        ("tool --api-key=abc --db-token 'x", "tool --api-key=[removed] --db-token [removed]"),
        (r"C:\py\python.exe -m pytest E:\Work\Shop\t", r"python.exe -m pytest .\t"),
        ("/opt/tools/bin/check --config D:/Private/s.toml", "check --config s.toml"),
        ("npm run test/unit --keep-going", "npm run test/unit --keep-going"),
    ):
        assert hide.command(text) == shown


def test_a_secret_argument_goes_as_a_whole() -> None:
    argv = ("tool", "--password", "two words", "--token=a b", "API_KEY=x", "-q", "--token")
    assert Check(argv, "web").public_name == (
        "tool --password [removed] --token=[removed] API_KEY=[removed] -q --token (in web)"
    )


@pytest.mark.parametrize(
    ("argument", "shown"),
    [
        ("-Dsonar.token=s3 cr3t", "-Dsonar.token=[removed]"),
        ("--spring.datasource.password=s3cr3t", "--spring.datasource.password=[removed]"),
        ("/p:Password=s3cr3t", "/p:Password=[removed]"),
        ("/password:s3cr3t", "/password:[removed]"),
        ("--token:s3cr3t", "--token:[removed]"),
        ("--//registry.local/:_authToken=s3cr3t", "--//registry.local/:_authToken=[removed]"),
        ("--define=api.key=s3cr3t", "--define=api.key=[removed]"),
        ("--api_key=p@s3cr3t", "--api_key=[removed]"),
        ("https://me:s3@cr3t@host/x", "https://me:[removed]@host/x"),
        ("https://host/x?a=1&token=s3cr3t", "https://host/x?a=1&token=[removed]"),
        ("tool --passphrase s3cr3t", "tool --passphrase [removed]"),
        ("tests/test_token.py::test_x[a=b]", "tests/test_token.py::test_x[a=b]"),
        ("--deselect=tests/test_token.py::test_x", "--deselect=tests/test_token.py::test_x"),
        ("token or secret", "token or secret"),
    ],
)
def test_names_of_secrets_in_every_spelling(argument: str, shown: str) -> None:
    assert Check(("run", argument, "-q")).public_name == f"run {shown} -q"
    if "s3 cr3t" not in argument:  # as text, a space ends the value
        assert passport._Hider.of({}).command(f"run {argument} -q") == f"run {shown} -q"


def test_notes_and_unknown_commands_show_no_password(tmp_path: Path, repo: Path) -> None:
    red = [sys.executable, "-c", "raise SystemExit(1)", "--password", "two words"]
    report, store = go(tmp_path, repo, "docs", commands=[red])
    with store:
        meta = store.meta(report.run_id or 0)
        text = markdown(store, report.run_id)
    assert "two words" in " ".join(report.notes), "the person at this computer sees all of it"
    assert "two words" not in meta["evidence"] and "two words" not in text
    assert "--password [removed]" in text
    long = Check(("tool", "x" * 400, "--token", "abc"))
    assert evidence.texts([f"failed: {long.name}"], [long]) == (f"failed: {long.public_name}",)
    ran = VerifyResult(False, "", ("tool --pin 1234",), failed=("tool --pin 1234",))
    found = evidence.Checked.of(ran, [long])
    assert found.commands == found.failed == (evidence.UNKNOWN,)


def test_the_commands_that_really_ran_are_shown(tmp_path: Path, repo: Path) -> None:
    report, store = go(tmp_path, repo)
    with store:
        run_id = report.run_id or 0
        found = evidence.load(store.meta(run_id))
        assert found is not None and found.after is not None and found.review_is_current
        after = found.after.model_copy(update={"commands": ("short check",)})
        evidence.save(store, run_id, found.model_copy(update={"after": after}))
        assert "Commands: `short check`" in markdown(store, run_id)


# ----------------------------------------------------------------------------- the CLI
def test_cli_writes_a_file_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "config"
    config.mkdir(exist_ok=True)
    state = (tmp_path / "state").as_posix()
    (config / "config.toml").write_text(f'state_dir = "{state}"\n', encoding="utf-8")
    with StateStore(tmp_path / "state" / "state.sqlite3") as store:
        run_id = store.start_run("run:auto")
        store.set_meta(run_id, "task", "привет")
        store.finish_run(run_id, "failed")
        asked = store.start_run("ask")
    monkeypatch.chdir(tmp_path)
    assert main(["report", str(run_id)]) == 0
    assert "привет" in capsys.readouterr().out
    assert main(["report", str(run_id), "--out", "r.html"]) == 0
    page = (tmp_path / "r.html").read_bytes()
    assert page.startswith(b"<!DOCTYPE html>") and "привет".encode() in page and b"\r" not in page
    assert main(["report", str(run_id), "--out", "r.html"]) == 2, "it is not overwritten"
    assert main(["report", str(run_id), "--out", "r.HTML", "--force", "--format", "md"]) == 2, (
        "a browser would run markup in it"
    )
    assert main(["report", str(run_id), "--out", "r.html", "--force"]) == 0
    assert main(["report", str(run_id), "--out", "r.md"]) == 0
    assert main(["report", str(asked)]) == 2
    assert main(["report", "99"]) == 2
