"""Inline Markdown link renderer (README.md, "Entry points")."""

from __future__ import annotations

import html
import re

_LINK_RE = re.compile(r"\[([^\]]+)\]\(((?:[^()]*|\([^()]*\))*)\)")


def render_inline(text: str) -> str:
    parts: list[str] = []
    cursor = 0
    for match in _LINK_RE.finditer(text):
        parts.append(html.escape(text[cursor : match.start()], quote=False))
        label = html.escape(match.group(1), quote=False)
        url = html.escape(match.group(2).strip(), quote=True)
        parts.append(f'<a href="{url}">{label}</a>')
        cursor = match.end()
    parts.append(html.escape(text[cursor:], quote=False))
    return "".join(parts)
