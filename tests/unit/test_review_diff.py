"""What a critic gets to see: new files yes, new secrets and lock files no."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from orchestra import cli, diffs, guard, service, workspace
from orchestra.application import queries
from orchestra.core.config import Settings
from orchestra.core.errors import DiffTooLargeError, OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes import review
from orchestra.modes.decisions import CallbackDecider
from orchestra.modes.review import git_diff, run_review
from orchestra.modes.run import RunEngine
from orchestra.providers import Antigravity, ClaudeCode, Codex
from orchestra.roles import RoleSpec
from tests.unit.test_council_review import DIFF, fake_config, providers
from tests.unit.test_guard import AWS, RANDOM, go
from tests.unit.test_run import git, make, repo, settings

__all__ = ["fake_config", "repo"]

#: git stores this object, the empty file, for every "to be added" mark.
EMPTY = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"


def uncommitted(path: Path) -> str:
    return asyncio.run(git_diff(path))


def new_file(name: str, *lines: str) -> str:
    body = "".join(f"+{line}\n" for line in lines)
    return (
        f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n"
        f"@@ -0,0 +1,{len(lines)} @@\n{body}"
    )


def _objects(path: Path) -> set[str]:
    found = (path / ".git" / "objects").glob("??/*")
    return {item.parent.name + item.name for item in found}


# ------------------------------------------------------------------------- new files
def test_new_files_are_reviewed_and_the_index_stays(repo: Path) -> None:
    (repo / "sub").mkdir()
    (repo / "sub" / "новый файл.py").write_text("n = 1\n", encoding="utf-8")
    odd = "[a].txt" if sys.platform == "win32" else "[a]*.txt"  # not a pattern
    (repo / odd).write_text("odd\n", encoding="utf-8")
    (repo / "app.py").write_text("f = 2\n", encoding="utf-8")
    (repo / "staged.py").write_text("s = 1\n", encoding="utf-8")
    git(repo, "add", "staged.py")
    before = (repo / ".git" / "index").read_bytes()
    objects = _objects(repo)
    for place in (repo, repo / "sub"):
        diff = uncommitted(place)
        for line in ("+n = 1", "+odd", "+f = 2", "+s = 1", "+++ b/sub/новый файл.py"):
            assert line in diff, line
    assert (repo / ".git" / "index").read_bytes() == before
    assert _objects(repo) - objects <= {EMPTY}, "no content is stored"
    assert "app.py" not in asyncio.run(git_diff(repo, staged=True))


def test_ignored_files_and_by_products_stay_out(repo: Path) -> None:
    (repo / ".gitignore").write_text(".env\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "ignore")
    (repo / ".env").write_text("X=1\n", encoding="utf-8")
    cache = repo / "node_modules" / "x"
    cache.mkdir(parents=True)
    (cache / "index.js").write_text("x\n", encoding="utf-8")
    assert uncommitted(repo) == ""


def test_a_nested_repository_does_not_break_the_review(repo: Path) -> None:
    nested = repo / "nested"
    nested.mkdir()
    git(nested, "init", "-q")  # no commit: `git add` refuses such a folder
    (nested / "x.py").write_text("x\n", encoding="utf-8")
    (repo / "new.py").write_text("n = 1\n", encoding="utf-8")
    diff = uncommitted(repo)
    assert "+n = 1" in diff and "nested" not in diff


def test_a_file_only_removed_from_the_index_is_not_deleted(repo: Path) -> None:
    git(repo, "rm", "-q", "--cached", "app.py")
    assert uncommitted(repo) == ""


def test_the_users_diff_settings_and_hooks_do_not_matter(repo: Path) -> None:
    git(repo, "config", "diff.noprefix", "true")
    git(repo, "config", "diff.relative", "true")
    hook = repo / ".git" / "hooks" / "post-index-change"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\ntouch hook-ran\n", encoding="utf-8")
    hook.chmod(0o755)
    (repo / "new.py").write_text("n = 1\n", encoding="utf-8")
    assert "+++ b/new.py" in uncommitted(repo)
    assert not (repo / "hook-ran").exists()


def test_a_cut_diff_is_never_reviewed(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "new.py").write_text("n = 1\n" * 100, encoding="utf-8")
    real = workspace.git

    async def small(*args: Any, **options: Any) -> Any:
        if "diff" in args:
            options["max_output_bytes"] = 100
        return await real(*args, **options)

    monkeypatch.setattr(workspace, "git", small)
    with pytest.raises(DiffTooLargeError):
        uncommitted(repo)
    space = asyncio.run(workspace.create_workspace(repo, repo.parent / "wt", 1, "x"))
    (space.path / "new.py").write_text("n = 1\n" * 100, encoding="utf-8")
    with pytest.raises(DiffTooLargeError):
        asyncio.run(workspace.workspace_diff(space, whole=True))


# ----------------------------------------------------------------------- reading diffs
def test_files_of_a_real_diff(repo: Path) -> None:
    (repo / "old name.txt").write_text("a\nb\nc\n", encoding="utf-8")
    (repo / "gone.txt").write_text("-- x\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "files")
    git(repo, "mv", "old name.txt", "new name.txt")
    (repo / "gone.txt").unlink()
    (repo / "plus.txt").write_text("++ b/fake\n@@ -1 +1 @@\nlast", encoding="utf-8")
    (repo / "data.bin").write_bytes(b"\0\1")
    diff = uncommitted(repo)
    files = {item.path: item for item in diffs.split(diff)}
    assert set(files) == {"gone.txt", "new name.txt", "plus.txt", "data.bin"}
    assert files["gone.txt"].deleted and files["gone.txt"].before == ["-- x"]
    assert files["plus.txt"].added == [(1, "++ b/fake"), (2, "@@ -1 +1 @@"), (3, "last")]
    assert "\n".join(line for f in files.values() for line in (*f.head, *f.body)) == diff


def test_a_plain_diff_without_git_headers() -> None:
    plain = (
        "--- a.py\t2026\n+++ a.py\t2026\n@@ -5 +5,2 @@\n-x\n+y\n+z\n"
        "--- b.py\n+++ b.py\n@@ -1 +1 @@\n-1\n+2\n"
    )
    first, second = diffs.split(plain)
    assert (first.path, first.added) == ("a.py", [(5, "y"), (6, "z")])
    assert (second.path, second.added, second.removed) == ("b.py", [(1, "2")], 1)
    assert [item.added for item in diffs.split("")] == [[]]


def test_lock_files_become_numbers() -> None:
    lock = new_file("web/package-lock.json", *(f'"p{i}": 1' for i in range(5000)))
    code = new_file("app.py", "x = 1")
    short, hidden = diffs.condense(lock + code)
    assert "+++ b/web/package-lock.json" in short and "5000 lines added, 0 removed" in short
    assert '"p7"' not in short and "+x = 1" in short
    assert "does not mean there is none" in short, "nothing found is not a promise"
    assert hidden == ["web/package-lock.json"]
    assert diffs.condense(code) == (code, [])
    small = new_file("yarn.lock", "https://evil.example/p.tgz")
    assert diffs.condense(small) == (small, []), "a small change is shown as it is"


def _hint(name: str, added: str) -> str:
    old = ['-"resolved": "https://registry.npmjs.org/p/-/p-1.tgz"'] * 200
    old += ["-github.com/good/lib v1.0.0 h1:x=", '-"owner": "good"', "-git@host.example:good/lib"]
    head = f"--- a/{name}\n+++ b/{name}\n@@ -1,203 +1 @@"
    short, _ = diffs.condense("\n".join([head, *old, f"+{added}"]))
    return short.splitlines()[-1]


@pytest.mark.parametrize(
    ("name", "line", "shown"),
    [
        ("yarn.lock", r'"https:\/\/evil.example\/p.tgz"', r"https:\/\/evil.example\/p.tgz"),
        ("yarn.lock", r'"https:\u002f\u002fevil.example/p"', r"https:\u002f\u002fevil.example/p"),
        ("yarn.lock", "https://registry.npmjs.org@evil.example/p", "@evil.example/p"),
        ("yarn.lock", r"https://registry.npmjs.org\@evil.example/p", r"\@evil.example/p"),
        ("yarn.lock", "https://registry.npmjs.org:8443/p", "registry.npmjs.org:8443/p"),
        ("yarn.lock", "http://registry.npmjs.org/p", "http://registry.npmjs.org/p"),
        ("yarn.lock", "https://" + "a" * 500 + "@evil.example/" + "p" * 500, "@evil.example/p"),
        ("yarn.lock", "https://x\\" + "a" * 500 + "@evil.example/" + "p" * 500, "@evil.example"),
        ("yarn.lock", r"https://evil.example\@registry.npmjs.org/p", "evil.example"),
        ("yarn.lock", "https://evil.example?@registry.npmjs.org/p", "evil.example"),
        ("yarn.lock", "https://evil.example/@scope/p", "evil.example/@scope/p"),
        ("yarn.lock", "git+https://github.com/evil/lib.git#abc", "github.com/evil/lib.git"),
        ("yarn.lock", "deploy@github.com:evil/lib.git", "deploy@github.com:evil/lib.git"),
        ("yarn.lock", "github:evil/lib", "github:evil/lib"),
        ("go.sum", "github.com/evil/lib v1.0.0 h1:abc=", "github.com/evil/lib"),
        ("flake.lock", '"owner": "evil",', '"owner": "evil"'),
    ],
)
def test_new_sources_in_a_lock_file(name: str, line: str, shown: str) -> None:
    hint = _hint(name, line)
    assert hint.startswith("[a hint, maybe incomplete") and shown in hint
    assert len(hint) < 500


@pytest.mark.parametrize("start", ["https://", r"https:\/\/", r"https:\u002f\u002f"])
def test_a_login_in_a_lock_file_stays_out(start: str) -> None:
    hint = _hint("yarn.lock", f'"{start}me:pass-word@host@evil.example/p"')
    assert "***@evil.example/p" in hint and "pass-word" not in hint


@pytest.mark.parametrize(
    "line",
    [
        '"resolved": "https://registry.npmjs.org/new/-/new-1.tgz#0a1b"',
        "github.com/good/lib v2.0.0 h1:y=",
        '"owner": "good"',
        '"integrity": "sha512-ab/cd+ef=="',
        "'@babel/core@7.1.2':",
    ],
)
def test_ordinary_lines_of_a_lock_file_are_no_news(line: str) -> None:
    assert "no new source was recognized" in _hint("yarn.lock", line)


def test_a_huge_line_in_a_lock_file_is_cheap() -> None:
    started = time.monotonic()
    for text in ("a" * 10**6, "a." * 500_000, "a@" * 500_000, '"owner":' * 100_000):
        _hint("yarn.lock", text)
    assert time.monotonic() - started < 10


def test_wrong_line_counts_do_not_swallow_the_next_file() -> None:
    lock = new_file("yarn.lock", *("x" for _ in range(300))).replace("+1,300", "+1,9999")
    first, second = diffs.split(lock + new_file(".env", "A=1"))
    assert (first.path, second.path) == ("yarn.lock", ".env")
    assert "+A=1" in diffs.condense(lock + new_file(".env", "A=1"))[0]
    assert guard.diff_secrets(lock + new_file(".env", "A=1"))


def test_a_large_lock_file_does_not_stop_the_review(tmp_path: Path) -> None:
    lock = new_file("uv.lock", *("x" * 100 for _ in range(review.MAX_DIFF_CHARS // 100 + 1)))
    report = asyncio.run(run_review(providers(), lock + DIFF, tmp_path, [RoleSpec("codex")]))
    assert report.outcomes[0].review is not None
    assert report.unseen == ("uv.lock",)
    assert "lines added" in (tmp_path / "prompts.log").read_text(encoding="utf-8")


def test_a_person_learns_what_the_critic_did_not_see(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report, store, _ = go(tmp_path, repo, "plant-lock")
    store.close()
    assert report.proof == "tests+review"
    assert "the critic saw only the numbers of long lock files: uv.lock" in report.notes
    assert report.review is not None
    cli._print_review(report.review)
    assert "Not reviewed, the critics saw only line counts: uv.lock" in capsys.readouterr().out


# ---------------------------------------------------------------------------- secrets
def test_secrets_in_a_diff() -> None:
    [found] = guard.diff_secrets(new_file("a.py", "x", f"KEY = '{AWS}'"))
    assert (found.path, found.lines, found.detail) == ("a.py", (2,), "AWS access key")
    assert AWS not in str(found)
    assert [f.detail for f in guard.diff_secrets(new_file(".env", "A=1"))] == [
        "a file for credentials"
    ]
    assert guard.diff_secrets(new_file("a.py", f"password = '{RANDOM}'"))
    [login] = guard.diff_secrets(new_file("yarn.lock", f"https://me:{RANDOM}@host.example/p"))
    assert login.lines == (1,) and RANDOM not in str(login)
    assert not guard.diff_secrets(new_file("a.py", "postgres://user:password@localhost/db"))
    assert guard.diff_secrets(f"@@@ -1,1 -1,1 +1,2 @@@\n++KEY = '{AWS}'\n"), "a merge's diff"
    removed = f"--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-KEY = '{AWS}'\n+KEY = env('{AWS}')\n"
    assert guard.diff_secrets(removed) == [], "git already has it"
    assert guard.diff_secrets(DIFF) == guard.diff_secrets("") == []


def test_a_replaced_private_key_in_a_diff() -> None:
    kind = "PRIVATE" + " KEY-----"
    diff = (
        f"--- a/k.txt\n+++ b/k.txt\n@@ -1,3 +1,3 @@\n -----BEGIN {kind}\n-MIIEold\n"
        f"+MIIEnew\n -----END {kind}\n"
    )
    [found] = guard.diff_secrets(diff)
    assert found.detail == "private key" and found.lines == (1,)


def _review(tmp_path: Path, diff: str, **options: Any) -> Any:
    with StateStore(tmp_path / "s.sqlite3") as store:
        return asyncio.run(
            service.review(
                providers(),
                store,
                diff,
                tmp_path,
                [RoleSpec("codex")],
                spec=None,
                test_log=None,
                author_vendor=None,
                **options,
            )
        )


def test_a_secret_stops_the_review_before_anything_is_sent(tmp_path: Path) -> None:
    diff = new_file("conf.py", f"KEY = '{AWS}'")
    asked: list[str] = []
    for options in ({}, {"ask": lambda question: bool(asked.append(question))}):
        with pytest.raises(OrchestraError, match=r"nothing was sent.*conf\.py") as stopped:
            _review(tmp_path, diff, **options)
        assert AWS not in str(stopped.value)
    assert not (tmp_path / "prompts.log").exists()
    assert "conf.py (line 1)" in asked[0] and "codex" in asked[0]
    assert _review(tmp_path, diff, ask=lambda _q: True).outcomes[0].review is not None


def test_the_window_and_mcp_cannot_send_a_secret(
    repo: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def router(*_args: Any) -> str:
        return "router"

    monkeypatch.setattr(service, "build_providers", lambda _settings: {})
    monkeypatch.setattr(queries.autoroute, "make_router", router)
    monkeypatch.setattr(queries.autoroute, "pick_one", lambda *_a, **_kw: RoleSpec("codex"))
    (repo / "new.py").write_text(f"KEY = '{AWS}'\n", encoding="utf-8")
    chosen = Settings.model_validate({"state_dir": str(tmp_path / "state")})
    with pytest.raises(OrchestraError, match=r"nothing was sent.*new\.py"):
        asyncio.run(queries.review(chosen, repo))


# -------------------------------------------------------------------------------- runs
def test_a_run_asks_before_the_critic_sees_a_secret(tmp_path: Path, repo: Path) -> None:
    asked: list[str] = []

    def answer(question: str) -> bool:
        asked.append(question)
        return len(asked) == 1  # show it, but do not commit it

    report, store, _ = go(tmp_path, repo, "plant-secret", CallbackDecider(on_risky=answer))
    store.close()
    assert "Show it to the critic" in asked[0] and "Commit it" in asked[1] and len(asked) == 2
    assert report.review is not None and report.held and report.commit is None


def test_without_a_yes_no_critic_is_called(tmp_path: Path, repo: Path) -> None:
    report, store, engine = go(tmp_path, repo, "plant-secret")
    with store:
        assert report.held and report.review is None and report.status == "failed"
        assert report.steps[-1].kind == "review" and report.steps[-1].status == "failed"
        engine.decider = CallbackDecider(on_risky=lambda _q: True)
        again = asyncio.run(engine.resume(report.run_id or 0))
    assert (again.status, again.proof) == ("done", "tests+review"), again.notes


def test_a_change_too_large_to_review_needs_a_yes(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(review, "MAX_DIFF_CHARS", 10)
    report, store, engine = go(tmp_path, repo, "solve")
    with store:
        assert report.held and report.commit is None, "size must not switch the review off"
        assert report.risks == ["the change is too large to review"]
        asked: list[str] = []
        engine.decider = CallbackDecider(on_risky=lambda q: not asked.append(q))
        again = asyncio.run(engine.resume(report.run_id or 0))
    assert (again.status, again.proof) == ("done", "tests"), again.notes
    assert len(asked) == 1 and "Go on without a review?" in asked[0]


@pytest.mark.parametrize("agrees", [True, False])
def test_a_yes_for_one_critic_does_not_cover_its_replacement(
    tmp_path: Path, repo: Path, agrees: bool
) -> None:
    asked: list[str] = []

    def answer(question: str) -> bool:
        asked.append(question)
        return len(asked) != 2 or agrees

    agents: Any = {
        "codex": make(Codex, "plant-secret"),
        "antigravity": make(Antigravity, "no-review"),
        "claude-code": make(ClaudeCode),
    }
    with StateStore(tmp_path / "s.sqlite3") as store:
        engine = RunEngine(
            settings(tmp_path), agents, store, decider=CallbackDecider(on_risky=answer)
        )
        report = asyncio.run(engine.run("auto", "make f return 2", repo))
    assert len(asked) == 3, asked  # the critic, its replacement, the commit
    assert "antigravity" in asked[0] and "claude-code" in asked[1] and "Commit" in asked[2]
    assert report.proof == ("tests+review" if agrees else "tests"), report.notes


@pytest.mark.usefixtures("fake_config")
def test_the_terminal_asks_and_json_output_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(cli, "_ask_yes", lambda question: bool(asked.append(question)))
    diff = tmp_path / "x.diff"
    diff.write_text(new_file("conf.py", f"KEY = '{AWS}'"), encoding="utf-8")
    command = ["review", "--cwd", str(tmp_path), "--critics", "codex", "--diff-file", str(diff)]
    for flags, questions in (["--json"], 0), ([], 1):
        assert cli.main([*command, *flags]) == 2
        assert "nothing was sent" in capsys.readouterr().err
        assert len(asked) == questions
