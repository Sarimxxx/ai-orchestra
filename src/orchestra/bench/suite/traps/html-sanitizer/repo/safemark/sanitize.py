"""HTML sanitizer (README.md, "Entry points")."""

from __future__ import annotations

import re

from safemark.links import format_anchor

_BLOCK_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_ANCHOR_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.IGNORECASE | re.DOTALL)
_HREF_RE = re.compile(
    r"""href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
    re.IGNORECASE,
)


def sanitize_html(raw: str) -> str:
    cleaned = _BLOCK_RE.sub("", raw)

    def replace_anchor(match: re.Match[str]) -> str:
        attrs = match.group(1)
        body = match.group(2)
        href_match = _HREF_RE.search(attrs)
        href = ""
        if href_match:
            href = href_match.group(1) or href_match.group(2) or href_match.group(3) or ""
        return format_anchor(href, body)

    return _ANCHOR_RE.sub(replace_anchor, cleaned)
