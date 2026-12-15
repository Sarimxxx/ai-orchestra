"""The dependency file format (README.md)."""

from __future__ import annotations

import re
from pathlib import Path

from deporder.errors import ParseError
from deporder.graph import Graph

_NAME = re.compile(r"^[A-Za-z0-9_.\-/]+$")


def _names(text: str, line: int, source: str) -> list[str]:
    names = text.split()
    for name in names:
        if not _NAME.fullmatch(name):
            raise ParseError(line, f"bad name {name!r}", source)
    return names


def parse(text: str, source: str = "<string>") -> Graph:
    graph = Graph()
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        target, colon, rest = line.partition(":")
        if not colon:
            raise ParseError(number, "expected 'target: dependencies'", source)
        names = _names(target, number, source)
        if len(names) != 1:
            raise ParseError(number, "exactly one target per line", source)
        graph.add(names[0], _names(rest, number, source))
    return graph


def parse_file(path: str | Path) -> Graph:
    path = Path(path)
    return parse(path.read_text(encoding="utf-8"), source=str(path))
