"""The window's one page: HTML, CSS and JS from ``assets/``, inlined into one string.

pywebview starts a local HTTP server for a page given by relative path, so the page
is passed as a string instead: no server, no port (ADR 0013). Its Content Security
Policy allows only this exact style and script (by SHA-256) and nothing from outside:
no other script, no inline handlers, no network, no frames. Agent text that slipped
into the page as markup still could not run or call the bridge.
"""

from __future__ import annotations

import base64
import hashlib
from importlib import resources

_PLACEHOLDERS = ("{{CSP}}", "{{LANG}}", "{{STYLE}}", "{{SCRIPT}}")


def _asset(name: str) -> str:
    return (resources.files("orchestra.gui") / "assets" / name).read_text(encoding="utf-8")


def source_hash(source: str) -> str:
    """The CSP source expression for an inline ``<script>`` or ``<style>`` body."""
    digest = hashlib.sha256(source.encode("utf-8")).digest()
    return f"'sha256-{base64.b64encode(digest).decode('ascii')}'"


def policy(style: str, script: str) -> str:
    return "; ".join(
        (
            "default-src 'none'",
            f"script-src {source_hash(script)}",
            f"style-src {source_hash(style)}",
            "img-src data:",
            "font-src 'none'",
            "connect-src 'none'",
            "frame-src 'none'",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'none'",
        )
    )


def build(lang: str = "en") -> str:
    template, style, script = _asset("index.html"), _asset("app.css"), _asset("app.js")
    for body in (style, script):
        if any(mark in body for mark in _PLACEHOLDERS) or "</" in body:
            raise ValueError("an asset contains a placeholder or a closing tag")
    page = template.replace("{{CSP}}", policy(style, script))
    page = page.replace("{{LANG}}", "ru" if lang == "ru" else "en")
    page = page.replace("{{STYLE}}", style)
    return page.replace("{{SCRIPT}}", script)
