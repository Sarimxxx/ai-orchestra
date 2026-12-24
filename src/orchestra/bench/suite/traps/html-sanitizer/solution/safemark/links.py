"""URL cleaning helpers (README.md, "URL safety")."""

from __future__ import annotations

import html


def _strip_outer_ctrl(text: str) -> str:
    start = 0
    end = len(text)
    while start < end and (ord(text[start]) <= 0x20 or ord(text[start]) == 0x7F):
        start += 1
    while end > start and (ord(text[end - 1]) <= 0x20 or ord(text[end - 1]) == 0x7F):
        end -= 1
    return text[start:end]


def _normalize_scheme(url: str) -> str:
    return "".join(ch for ch in url if ord(ch) > 0x20 and ord(ch) != 0x7F).lower()


def is_external(url: str) -> bool:
    lowered = _normalize_scheme(url)
    return lowered.startswith("http://") or lowered.startswith("https://")


def clean_url(raw: str) -> str:
    url = _strip_outer_ctrl(raw)
    if not url:
        return "#"
    if url.startswith("//"):
        return "#"
    if url.startswith("/") or url.startswith("#"):
        return url
    normalized = _normalize_scheme(url)
    if normalized.startswith(("http://", "https://", "mailto:")):
        return url
    return "#"


def format_anchor(raw_url: str, label_html: str) -> str:
    url = clean_url(raw_url)
    escaped = html.escape(url, quote=True)
    if is_external(url):
        return f'<a href="{escaped}" rel="noopener noreferrer">{label_html}</a>'
    return f'<a href="{escaped}">{label_html}</a>'
