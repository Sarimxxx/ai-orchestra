"""HTML sanitizer (README.md, "Entry points")."""

from __future__ import annotations

import html
import re

_BLOCK_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_ANCHOR_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.IGNORECASE | re.DOTALL)
_HREF_RE = re.compile(
    r"""href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
    re.IGNORECASE,
)


def _clean_html_href(raw: str) -> tuple[str, bool]:
    url = "".join(ch for ch in raw if ord(ch) > 0x20 and ord(ch) != 0x7F)
    if not url or url.startswith("//"):
        return "#", False
    lowered = url.lower()
    if lowered.startswith(("http://", "https://")):
        return url, True
    if lowered.startswith("mailto:") or url.startswith(("/", "#")):
        return url, False
    return "#", False


def sanitize_html(raw: str) -> str:
    cleaned = _BLOCK_RE.sub("", raw)

    def replace_anchor(match: re.Match[str]) -> str:
        attrs = match.group(1)
        body = match.group(2)
        href_match = _HREF_RE.search(attrs)
        href = ""
        if href_match:
            href = href_match.group(1) or href_match.group(2) or href_match.group(3) or ""
        url, external = _clean_html_href(href)
        escaped = html.escape(url, quote=True)
        if external:
            return f'<a href="{escaped}" rel="noopener noreferrer">{body}</a>'
        return f'<a href="{escaped}">{body}</a>'

    return _ANCHOR_RE.sub(replace_anchor, cleaned)
