from __future__ import annotations

import stat
from pathlib import Path

import pytest

from orchestra.core.scratch import agent_dir, new_agent_dir, rmtree


def test_agent_dir_is_created_and_removed(tmp_path: Path) -> None:
    with agent_dir("probe-", parent=tmp_path) as folder:
        assert folder.parent == tmp_path
        assert folder.name.startswith("probe-")
        (folder / "x.txt").write_text("x", encoding="utf-8")
    assert not folder.exists()


def test_default_parent_is_the_temp_dir() -> None:
    import tempfile

    with agent_dir("orchestra-test-") as folder:
        assert folder.parent == Path(tempfile.gettempdir()).resolve()


def test_rmtree_handles_read_only_files(tmp_path: Path) -> None:
    folder = new_agent_dir(tmp_path, "ro-")
    target = folder / "objects" / "pack"
    target.mkdir(parents=True)
    (target / "blob").write_bytes(b"x")
    (target / "blob").chmod(stat.S_IREAD)
    rmtree(folder)
    assert not folder.exists()
    rmtree(folder)  # already gone: no error


def test_rmtree_does_not_follow_links(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    folder = new_agent_dir(tmp_path, "links-")
    try:
        (folder / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("creating symlinks needs a privilege on this machine")
    rmtree(folder)
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep"
