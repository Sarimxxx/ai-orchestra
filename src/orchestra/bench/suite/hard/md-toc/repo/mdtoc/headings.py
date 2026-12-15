"""Finding headings in Markdown (README.md, "Headings")."""

from __future__ import annotations

import re
from dataclasses import dataclass

_ATX = re.compile(r"^(#{1,6})\s+(.*)$")
NO_TOC = "<!-- no-toc -->"


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    #: 1-based line number of the heading text.
    line: int
    in_toc: bool = True


def find_headings(text: str) -> list[Heading]:
    headings = []
    for number, line in enumerate(text.splitlines(), 1):
        found = _ATX.match(line)
        if found is None:
            continue
        title = found[2].strip()
        in_toc = not title.endswith(NO_TOC)
        if not in_toc:
            title = title[: -len(NO_TOC)].strip()
        headings.append(Heading(len(found[1]), title, number, in_toc))
    return headings
