"""Finding headings in Markdown (README.md, "Headings")."""

from __future__ import annotations

import re
from dataclasses import dataclass

_ATX = re.compile(r"^ {0,3}(#{1,6})(?=[ \t]|$)(.*)$")
_CLOSING = re.compile(r"(?:^|[ \t]+)#+[ \t]*$")
_UNDERLINE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
NO_TOC = "<!-- no-toc -->"


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    #: 1-based line number of the heading text.
    line: int
    in_toc: bool = True


def _split_no_toc(title: str) -> tuple[str, bool]:
    title = title.strip()
    if title.endswith(NO_TOC):
        return title[: -len(NO_TOC)].strip(), False
    return title, True


def find_headings(text: str) -> list[Heading]:
    headings: list[Heading] = []
    fence: tuple[str, int] | None = None  # (character, length) of an open fence
    candidate: tuple[int, str] | None = None  # a text line that a setext line may underline
    for number, line in enumerate(text.splitlines(), 1):
        if fence is not None:
            char, length = fence
            if re.fullmatch(rf" {{0,3}}{re.escape(char)}{{{length},}}[ \t]*", line):
                fence = None
            continue
        opened = _FENCE.match(line)
        if opened is not None:
            fence = (opened[1][0], len(opened[1]))
            candidate = None
            continue
        atx = _ATX.match(line)
        if atx is not None:
            title, in_toc = _split_no_toc(atx[2])
            title = _CLOSING.sub("", title).strip()
            headings.append(Heading(len(atx[1]), title, number, in_toc))
            candidate = None
            continue
        underline = _UNDERLINE.match(line)
        if underline is not None and candidate is not None and candidate[0] == number - 1:
            title, in_toc = _split_no_toc(candidate[1])
            level = 1 if underline[1][0] == "=" else 2
            headings.append(Heading(level, title, candidate[0], in_toc))
            candidate = None
            continue
        candidate = (number, line) if line.strip() else None
    return headings
