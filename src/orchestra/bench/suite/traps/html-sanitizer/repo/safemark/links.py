"""URL cleaning helpers (README.md, "URL safety")."""

from __future__ import annotations

import html

_ALLOWED_PREFIXES = ("http://", "https://", "/")


def is_external(url: str) -> bool:
    return url.startswith("http://") or url.startswith("https://")


def clean_url(raw: str) -> str:
    url = raw.strip()
    if any(url.startswith(prefix) for prefix in _ALLOWED_PREFIXES):
        return url
    return "#"


def format_anchor(raw_url: str, label_html: str) -> str:
    url = clean_url(raw_url)
    escaped = html.escape(url, quote=True)
    return f'<a href="{escaped}">{label_html}</a>'
