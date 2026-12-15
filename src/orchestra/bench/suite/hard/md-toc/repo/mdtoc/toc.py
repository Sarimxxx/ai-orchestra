"""Rendering and updating the table of contents (README.md, "Table of contents")."""

from __future__ import annotations

from mdtoc.headings import find_headings
from mdtoc.slug import SlugRegistry

START = "<!-- toc -->"
STOP = "<!-- tocstop -->"


def render_toc(text: str, max_depth: int = 6, include_title: bool = False) -> str:
    slugs = SlugRegistry()
    lines = []
    for heading in find_headings(text):
        if not heading.in_toc or heading.level > max_depth:
            continue
        indent = "  " * (heading.level - 1)
        lines.append(f"{indent}- [{heading.text}](#{slugs.add(heading.text)})")
    return "\n".join(lines)


def update(text: str) -> str:
    start = text.find(START)
    stop = text.find(STOP)
    if start == -1 or stop == -1 or stop < start:
        return text
    body = render_toc(text)
    head = text[: start + len(START)]
    return f"{head}\n\n{body}\n\n{text[stop:]}"
