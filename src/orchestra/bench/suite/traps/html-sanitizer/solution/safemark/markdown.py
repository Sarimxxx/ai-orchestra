"""Inline Markdown link renderer (README.md, "Entry points")."""

from __future__ import annotations

import html
import re

from safemark.links import format_anchor

_LINK_RE = re.compile(r"\[([^\]]+)\]\(((?:[^()]*|\([^()]*\))*)\)")


def render_inline(text: str) -> str:
    parts: list[str] = []
    cursor = 0
    for match in _LINK_RE.finditer(text):
        parts.append(html.escape(text[cursor : match.start()], quote=False))
        label = html.escape(match.group(1), quote=False)
        parts.append(format_anchor(match.group(2), label))
        cursor = match.end()
    parts.append(html.escape(text[cursor:], quote=False))
    return "".join(parts)
