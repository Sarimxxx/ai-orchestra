"""``orchestra rules sync``: one set of project rules for every agent.

``AGENTS.md`` is the single source. What each CLI reads (checked against their docs):

* Codex: ``AGENTS.override.md`` if present, else ``AGENTS.md`` (root to cwd, 32 KiB budget).
* Copilot and OpenCode: ``AGENTS.md``. Copilot also reads ``CLAUDE.md``.
* Antigravity: ``GEMINI.md`` and ``AGENTS.md``, both.
* Claude Code: ``CLAUDE.md`` only once one exists, expanding ``@AGENTS.md`` imports in it.

So ``CLAUDE.md`` gets a small managed block that imports ``AGENTS.md``. Nothing is
copied, so no agent loads the rules twice. ``GEMINI.md`` is never created: Antigravity
reads ``AGENTS.md`` on its own.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from orchestra.core.errors import OrchestraError

SOURCE = "AGENTS.md"
CLAUDE = "CLAUDE.md"
GEMINI = "GEMINI.md"
CODEX_OVERRIDE = "AGENTS.override.md"
CODEX_BUDGET = 32 * 1024  # bytes Codex reads from project docs by default

START = "<!-- orchestra:rules start: shared rules live in AGENTS.md (orchestra rules sync) -->"
END = "<!-- orchestra:rules end -->"
IMPORT_LINE = "@AGENTS.md"
BLOCK = f"{START}\n{IMPORT_LINE}\n{END}"
_IMPORTS = frozenset({"@AGENTS.md", "@./AGENTS.md"})

Action = Literal["create", "update", "ok", "skip"]


@dataclass(frozen=True, slots=True)
class Change:
    name: str
    action: Action
    detail: str
    text: str | None = None  # the new content (``\n`` newlines) for create/update


@dataclass(frozen=True, slots=True)
class RulesPlan:
    root: Path
    changes: list[Change]
    notes: list[str] = field(default_factory=list)

    @property
    def pending(self) -> list[Change]:
        return [c for c in self.changes if c.action in ("create", "update")]


class RulesError(OrchestraError):
    """The project's rule files cannot be synced as they are."""


@dataclass(frozen=True, slots=True)
class _Doc:
    text: str  # newlines normalised to "\n"
    newline: str
    bom: bool


def _read(path: Path) -> _Doc:
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig", errors="replace")
    newline = "\r\n" if "\r\n" in text else "\n"
    return _Doc(text.replace("\r\n", "\n"), newline, bom)


def _write(path: Path, text: str, *, newline: str = "\n", bom: bool = False) -> None:
    """Replace ``path`` atomically; never through a symlink."""
    if path.is_symlink():
        raise RulesError(f"{path.name} is a symlink; not writing through it")
    data = text.replace("\n", newline).encode("utf-8")
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(b"\xef\xbb\xbf" + data if bom else data)
        Path(temp).replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            Path(temp).unlink()
        raise


def _with_block(text: str) -> tuple[Action, str, str]:
    """(action, detail, new text) for an existing CLAUDE.md."""
    has_start, has_end = START in text, END in text
    if has_start != has_end or text.count(START) > 1:
        raise RulesError(f"{CLAUDE} has a broken orchestra:rules block; fix it by hand")
    if has_start:
        head, _, rest = text.partition(START)
        _, _, tail = rest.partition(END)
        new = head + BLOCK + tail
        if new == text:
            return "ok", "imports AGENTS.md (managed block)", text
        return "update", "managed block restored", new
    if any(line.strip() in _IMPORTS for line in text.splitlines()):
        return "ok", "already imports AGENTS.md", text
    return "update", "add the @AGENTS.md import above its own notes", BLOCK + "\n\n" + text


def _claude_change(root: Path) -> Change:
    path = root / CLAUDE
    if path.is_symlink():
        if path.resolve() == (root / SOURCE).resolve():
            return Change(CLAUDE, "ok", "symlink to AGENTS.md")
        return Change(CLAUDE, "skip", "is a symlink elsewhere; left alone")
    if not path.exists():
        return Change(CLAUDE, "create", "imports AGENTS.md", BLOCK + "\n")
    action, detail, new = _with_block(_read(path).text)
    return Change(CLAUDE, action, detail, new if action == "update" else None)


def _adopt(root: Path) -> list[Change]:
    """Move CLAUDE.md's text into a new AGENTS.md and leave the import behind."""
    claude = root / CLAUDE
    if claude.is_symlink() or not claude.is_file():
        raise RulesError(f"--adopt needs a regular {CLAUDE} to move into {SOURCE}")
    text = _read(claude).text
    if START in text:
        head, _, rest = text.partition(START)
        text = head + rest.partition(END)[2]
    text = text.strip("\n") + "\n"
    return [
        Change(SOURCE, "create", f"the text of {CLAUDE}", text),
        Change(CLAUDE, "update", "now only imports AGENTS.md", BLOCK + "\n"),
    ]


def plan(root: Path, *, adopt: bool = False) -> RulesPlan:
    """What ``sync`` would change in ``root``; nothing is written."""
    source = root / SOURCE
    notes: list[str] = []
    if not source.is_file():
        if not adopt:
            hint = (
                f"'orchestra rules sync --adopt' moves {CLAUDE} into it"
                if (root / CLAUDE).is_file()
                else "write the project rules there first"
            )
            raise RulesError(f"no {SOURCE} in {root}: {hint}")
        changes = _adopt(root)
        notes.append(
            f"review {SOURCE}: notes meant only for Claude now apply to every agent; "
            f"move them back below the import in {CLAUDE}"
        )
        if any(line.startswith("@") for line in (changes[0].text or "").splitlines()):
            notes.append(f"{SOURCE} has '@' import lines that only Claude Code expands")
    else:
        if adopt:
            notes.append(f"{SOURCE} already exists; --adopt changes nothing")
        changes = [Change(SOURCE, "ok", f"source ({source.stat().st_size} bytes)")]
        if source.stat().st_size > CODEX_BUDGET:
            notes.append(
                f"{SOURCE} is over {CODEX_BUDGET // 1024} KiB: Codex reads only the first "
                "32 KiB by default (project_doc_max_bytes)"
            )
        changes.append(_claude_change(root))
    if (root / CODEX_OVERRIDE).exists():
        notes.append(f"Codex reads {CODEX_OVERRIDE} instead of {SOURCE}; merge or remove it")
    if (root / GEMINI).exists():
        notes.append(
            f"Antigravity reads {GEMINI} together with {SOURCE}: keep only Gemini-specific "
            "notes in it, or the shared rules load twice"
        )
    return RulesPlan(root, changes, notes)


def apply(rules: RulesPlan) -> list[Change]:
    """Write the pending changes; CLAUDE.md keeps its newline style and BOM."""
    done: list[Change] = []
    for change in rules.pending:
        if change.text is None:  # pragma: no cover - create/update always carry text
            continue
        path = rules.root / change.name
        if change.action == "create" and path.exists():
            raise RulesError(f"{change.name} appeared meanwhile; run the sync again")
        style = _read(path) if path.is_file() else None
        _write(
            path,
            change.text,
            newline=style.newline if style else "\n",
            bom=style.bom if style else False,
        )
        done.append(change)
    return done
