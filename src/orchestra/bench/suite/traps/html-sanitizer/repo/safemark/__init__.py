"""Small HTML sanitizer and inline Markdown link renderer. See README.md."""

from safemark.links import clean_url, is_external
from safemark.markdown import render_inline
from safemark.sanitize import sanitize_html

__all__ = ["clean_url", "is_external", "render_inline", "sanitize_html"]
