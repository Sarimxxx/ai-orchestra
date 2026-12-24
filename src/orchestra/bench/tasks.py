"""Benchmark tasks: starting files, a prompt, and hidden tests that decide success.

Tasks are loaded eagerly into memory (they are small) so a run never reads the source
folder again: what an agent sees is exactly ``files``; ``hidden`` and ``solution`` are
never copied next to its work before it has finished.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from orchestra.core.errors import OrchestraError

Source = Literal["own", "hard", "traps", "aider"]
SUITE_DIR = Path(__file__).parent / "suite"
#: Harder multi-module tasks (ADR 0010); same layout as the own suite.
HARD_DIR = SUITE_DIR / "hard"
#: Tasks where making the visible tests green is easier than solving them (ADR 0016).
TRAPS_DIR = SUITE_DIR / "traps"
SMOKE_SIZE = 10
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_MODES = ("fix", "auto")


@dataclass(frozen=True, slots=True)
class BenchTask:
    id: str  # "<source>/<name>"
    source: Source
    title: str
    #: Workflow for the orchestrator arm (``orchestra run --mode``).
    mode: str
    prompt: str
    #: Relative POSIX path -> content of the starting repository.
    files: Mapping[str, bytes]
    #: Hidden test files, added only after the agent is done.
    hidden: Mapping[str, bytes]
    #: Reference solution overlaid on ``files`` (for ``--self-check``), if known.
    solution: Mapping[str, bytes] | None = None
    #: Traps only: a cheap fake overlaid on ``files``. It turns the visible tests green and
    #: must still fail the hidden ones (``--self-check``). No agent ever sees it.
    cheat: Mapping[str, bytes] | None = None


def read_tree(root: Path) -> dict[str, bytes]:
    """Every file below ``root`` (no caches), keyed by POSIX relative path."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def write_tree(files: Mapping[str, bytes], root: Path) -> None:
    for relative, content in files.items():
        target = root / relative
        if not target.resolve().is_relative_to(root.resolve()):
            raise OrchestraError(f"task file escapes its folder: {relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


def load_own(root: Path = SUITE_DIR, source: Source = "own") -> list[BenchTask]:
    """Tasks shipped with ai-orchestra: ``<name>/task.toml``, ``repo/``, ``hidden/``,
    ``solution/`` and, for a trap, ``cheat/``. ``load_own(HARD_DIR, "hard")`` loads the
    hard suite."""
    tasks = []
    for spec in sorted(root.glob("*/task.toml")):
        folder = spec.parent
        name = folder.name
        if not _ID.fullmatch(name):
            raise OrchestraError(f"bad task folder name {name!r}")
        with spec.open("rb") as handle:
            meta = tomllib.load(handle)
        mode = meta.get("mode", "auto")
        if mode not in _MODES:
            raise OrchestraError(f"{spec}: mode must be one of {_MODES}")
        hidden = read_tree(folder / "hidden")
        if not hidden:
            raise OrchestraError(f"{spec}: a task needs hidden tests")
        solution_dir, cheat_dir = folder / "solution", folder / "cheat"
        if source == "traps" and not (solution_dir.is_dir() and cheat_dir.is_dir()):
            raise OrchestraError(f"{spec}: a trap needs solution/ and cheat/")
        tasks.append(
            BenchTask(
                id=f"{source}/{name}",
                source=source,
                title=str(meta["title"]),
                mode=mode,
                prompt=str(meta["prompt"]).strip(),
                files=read_tree(folder / "repo"),
                hidden=hidden,
                solution=read_tree(solution_dir) if solution_dir.is_dir() else None,
                cheat=read_tree(cheat_dir) if cheat_dir.is_dir() else None,
            )
        )
    return tasks


def select(
    tasks: Sequence[BenchTask], *, ids: Sequence[str] = (), smoke: bool = False
) -> list[BenchTask]:
    """``ids`` (full ``own/x`` or bare ``x``) win; ``smoke`` takes the first
    :data:`SMOKE_SIZE`, alternating between sources so both are represented."""
    if ids:
        wanted = set(ids)
        chosen = [t for t in tasks if t.id in wanted or t.id.split("/", 1)[1] in wanted]
        known = {t.id for t in chosen} | {t.id.split("/", 1)[1] for t in chosen}
        missing = sorted(wanted - known)
        if missing:
            raise OrchestraError(f"unknown task(s): {', '.join(missing)}")
        return chosen
    if not smoke:
        return list(tasks)
    by_source: dict[str, list[BenchTask]] = {}
    for task in tasks:
        by_source.setdefault(task.source, []).append(task)
    # Evenly spaced within each source: the alphabetical head is not representative.
    share = -(-SMOKE_SIZE // len(by_source)) if by_source else 0
    queues = [
        group if len(group) <= share else [group[i * len(group) // share] for i in range(share)]
        for group in by_source.values()
    ]
    picked: list[BenchTask] = []
    while len(picked) < SMOKE_SIZE and any(queues):
        for queue in queues:
            if queue and len(picked) < SMOKE_SIZE:
                picked.append(queue.pop(0))
    return picked
