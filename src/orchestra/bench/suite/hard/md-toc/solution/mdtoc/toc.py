"""Rendering and updating the table of contents (README.md, "Table of contents")."""

from __future__ import annotations

from mdtoc.headings import find_headings
from mdtoc.slug import SlugRegistry

START = "<!-- toc -->"
STOP = "<!-- tocstop -->"


def render_toc(text: str, max_depth: int = 6, include_title: bool = False) -> str:
    slugs = SlugRegistry()
    entries = []
    for index, heading in enumerate(find_headings(text)):
        slug = slugs.add(heading.text)  # every heading counts for numbering
        if not heading.in_toc:
            continue
        if index == 0 and heading.level == 1 and not include_title:
            continue
        entries.append((heading.level, heading.text, slug))
    if not entries:
        return ""
    lowest = min(level for level, _text, _slug in entries)
    return "\n".join(
        f"{'  ' * (level - lowest)}- [{title}](#{slug})"
        for level, title, slug in entries
        if level < lowest + max_depth
    )


def update(text: str) -> str:
    start = text.find(START)
    stop = text.find(STOP)
    if start == -1 or stop == -1 or stop < start:
        return text
    body = render_toc(text)
    head = text[: start + len(START)]
    return f"{head}\n\n{body}\n\n{text[stop:]}"
