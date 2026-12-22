"""Everything the CLI prints is free of escape and control characters."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from orchestra.cli import main
from orchestra.core import terminal
from orchestra.core.state import StateStore
from orchestra.service import STATE_FILE_NAME

EVIL = "\x1b[2K\x1b]0;title\x07\r\u202e\x00\x9b"


def test_block_keeps_lines_and_drops_controls() -> None:
    assert terminal.block("a\r\nb\tc\n") == "a\nb\tc\n"
    assert terminal.block(f"ok{EVIL}done") == "okdone"
    assert terminal.block("split \x1b") + terminal.block("[2K tail") == "split [2K tail"


def test_safe_stream_and_guard() -> None:
    raw = io.StringIO()
    stream = terminal.SafeStream(raw)
    assert stream.write(f"x{EVIL}y\n") == len(f"x{EVIL}y\n")
    stream.flush()
    assert raw.getvalue() == "xy\n"
    assert stream.writable() and not stream.isatty()
    before = sys.stdout, sys.stderr
    with terminal.guarded():
        assert isinstance(sys.stdout, terminal.SafeStream)
        with terminal.guarded():  # nested: not wrapped twice
            assert not isinstance(sys.stdout.raw, terminal.SafeStream)
    assert (sys.stdout, sys.stderr) == before


def test_cli_output_is_cleaned_whatever_prints_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with StateStore(tmp_path / "state" / STATE_FILE_NAME) as store:
        run_id = store.start_run("run:auto")
        store.set_meta(run_id, "role.worker", f"codex{EVIL}")  # printed as is by history
        store.set_meta(run_id, "task", f"fix it{EVIL}")
        store.set_step(run_id, 0, "implement", "done", f"edited{EVIL}")
        store.finish_run(run_id, "done")
    assert main(["history", str(run_id)]) == 0
    out = capsys.readouterr().out
    assert "codex" in out and "fix it" in out and "edited" in out
    assert not any(ch in out for ch in "\x1b\x07\r\u202e\x00\x9b")


def test_invisible_unicode_tags_are_dropped_everywhere() -> None:
    from orchestra import prompts
    from orchestra.core import progress

    # audit R14: "ASCII smuggling" in tag characters, variation selectors, zero-width
    hidden = "y" + "".join(chr(c) for c in (0xE0041, 0xE0042, 0xFE0F, 0xE0100, 0x200B)) + "z"
    assert terminal.block(hidden) == "yz"
    assert progress.clean(hidden) == "y z"
    assert prompts.data_block("X", hidden).count("yz") == 1  # not hex: the boundary is


def test_a_denied_agent_gets_a_hint() -> None:
    from orchestra import hints
    from orchestra.providers import TaskResult

    result = TaskResult(provider="antigravity", ok=False, text="", model=None, error="denied")
    hint = hints.for_result(result)  # audit C12
    assert hint is not None and "only read" in hint
