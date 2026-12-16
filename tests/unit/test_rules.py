from __future__ import annotations

from pathlib import Path

import pytest

from orchestra import rules
from orchestra.cli import main

SHARED = "# Rules\n\nRun the tests.\n"


def project(tmp_path: Path, **files: str) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    for name, text in files.items():
        (root / name.replace("_", ".")).write_bytes(text.encode("utf-8"))
    return root


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def test_creates_claude_md_that_imports_agents(tmp_path: Path) -> None:
    root = project(tmp_path, AGENTS_md=SHARED)
    found = rules.plan(root)
    assert [(c.name, c.action) for c in found.changes] == [
        ("AGENTS.md", "ok"),
        ("CLAUDE.md", "create"),
    ]
    assert [c.name for c in rules.apply(found)] == ["CLAUDE.md"]
    assert read(root / "CLAUDE.md") == rules.BLOCK + "\n"
    assert read(root / "AGENTS.md") == SHARED  # the source is never written
    assert rules.plan(root).pending == []  # idempotent


def test_existing_claude_md_keeps_its_notes_and_style(tmp_path: Path) -> None:
    notes = "﻿# Claude only\r\nUse plan mode.\r\n"
    root = project(tmp_path, AGENTS_md=SHARED, CLAUDE_md=notes)
    found = rules.plan(root)
    assert found.changes[1].action == "update"
    rules.apply(found)
    raw = (root / "CLAUDE.md").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM kept
    text = raw.decode("utf-8-sig")
    assert text == (rules.BLOCK + "\n\n# Claude only\nUse plan mode.\n").replace("\n", "\r\n")
    assert rules.plan(root).changes[1].action == "ok"


def test_manual_import_counts_as_synced(tmp_path: Path) -> None:
    root = project(tmp_path, AGENTS_md=SHARED, CLAUDE_md="notes\n\n  @./AGENTS.md\n")
    change = rules.plan(root).changes[1]
    assert (change.action, change.detail) == ("ok", "already imports AGENTS.md")


def test_edited_block_is_restored(tmp_path: Path) -> None:
    edited = f"top\n{rules.START}\n@OTHER.md\n{rules.END}\nbottom\n"
    root = project(tmp_path, AGENTS_md=SHARED, CLAUDE_md=edited)
    found = rules.plan(root)
    assert found.changes[1].action == "update"
    rules.apply(found)
    assert read(root / "CLAUDE.md") == f"top\n{rules.BLOCK}\nbottom\n"


@pytest.mark.parametrize(
    "text",
    [
        f"{rules.START}\n@AGENTS.md\n",
        f"@AGENTS.md\n{rules.END}\n",
        f"{rules.BLOCK}\n{rules.BLOCK}\n",
    ],
)
def test_broken_block_is_refused(tmp_path: Path, text: str) -> None:
    root = project(tmp_path, AGENTS_md=SHARED, CLAUDE_md=text)
    with pytest.raises(rules.RulesError, match="broken"):
        rules.plan(root)


def test_missing_source(tmp_path: Path) -> None:
    with pytest.raises(rules.RulesError, match="write the project rules"):
        rules.plan(project(tmp_path))
    with pytest.raises(rules.RulesError, match="--adopt needs"):
        rules.plan(tmp_path / "proj", adopt=True)


def test_adopt_moves_claude_md(tmp_path: Path) -> None:
    root = project(tmp_path, CLAUDE_md="# Notes\n@docs/extra.md\n\n")
    with pytest.raises(rules.RulesError, match="--adopt"):
        rules.plan(root)
    found = rules.plan(root, adopt=True)
    assert [(c.name, c.action) for c in found.changes] == [
        ("AGENTS.md", "create"),
        ("CLAUDE.md", "update"),
    ]
    assert any("'@' import" in note for note in found.notes)
    rules.apply(found)
    assert read(root / "AGENTS.md") == "# Notes\n@docs/extra.md\n"
    assert read(root / "CLAUDE.md") == rules.BLOCK + "\n"
    again = rules.plan(root, adopt=True)
    assert again.pending == []
    assert any("already exists" in note for note in again.notes)


def test_adopt_drops_an_old_block(tmp_path: Path) -> None:
    root = project(tmp_path, CLAUDE_md=f"{rules.BLOCK}\n\nkeep me\n")
    found = rules.plan(root, adopt=True)
    assert found.changes[0].text == "keep me\n"


def test_notes_for_override_size_and_gemini(tmp_path: Path) -> None:
    big = "x" * (rules.CODEX_BUDGET + 1)
    root = project(tmp_path, AGENTS_md=big, AGENTS_override_md="o", GEMINI_md="g")
    notes = " ".join(rules.plan(root).notes)
    assert "32 KiB" in notes
    assert "AGENTS.override.md instead" in notes
    assert "Antigravity reads GEMINI.md" in notes
    assert read(root / "GEMINI.md") == "g"  # never touched


def test_apply_refuses_a_file_that_appeared(tmp_path: Path) -> None:
    root = project(tmp_path, AGENTS_md=SHARED)
    found = rules.plan(root)
    (root / "CLAUDE.md").write_bytes(b"mine\n")
    with pytest.raises(rules.RulesError, match="appeared"):
        rules.apply(found)
    assert read(root / "CLAUDE.md") == "mine\n"


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("creating symlinks needs a privilege on this machine")


def test_symlinks_are_never_written(tmp_path: Path) -> None:
    root = project(tmp_path, AGENTS_md=SHARED)
    _symlink(root / "CLAUDE.md", root / "AGENTS.md")
    assert rules.plan(root).changes[1].detail == "symlink to AGENTS.md"
    outside = tmp_path / "outside.md"
    outside.write_text("x", encoding="utf-8")
    (root / "CLAUDE.md").unlink()
    _symlink(root / "CLAUDE.md", outside)
    assert rules.plan(root).changes[1].action == "skip"
    with pytest.raises(rules.RulesError, match="symlink"):
        rules._write(root / "CLAUDE.md", "y")
    assert outside.read_text(encoding="utf-8") == "x"


def test_write_cleans_up_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "CLAUDE.md"

    def boom(self: Path, other: Path) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", boom)
    with pytest.raises(OSError, match="disk full"):
        rules._write(target, "text")
    assert list(tmp_path.iterdir()) == []


def test_cli_check_then_sync(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = project(tmp_path, AGENTS_md=SHARED)
    assert main(["rules", "sync", "--check", "--cwd", str(root)]) == 1
    out = capsys.readouterr().out
    assert "[NEW ] CLAUDE.md  will create: imports AGENTS.md" in out
    assert not (root / "CLAUDE.md").exists()
    assert main(["rules", "sync", "--cwd", str(root)]) == 0
    assert "wrote CLAUDE.md" in capsys.readouterr().out
    assert main(["rules", "sync", "--check", "--cwd", str(root)]) == 0
    assert "[OK  ] CLAUDE.md" in capsys.readouterr().out


def test_cli_missing_source_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = project(tmp_path)
    assert main(["rules", "sync", "--cwd", str(root)]) == 2
    assert "no AGENTS.md" in capsys.readouterr().err
