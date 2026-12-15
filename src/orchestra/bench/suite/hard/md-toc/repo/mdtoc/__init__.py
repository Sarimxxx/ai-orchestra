"""Table of contents for Markdown. See README.md."""

from mdtoc.headings import Heading, find_headings
from mdtoc.slug import SlugRegistry, slugify
from mdtoc.toc import render_toc, update

__all__ = ["Heading", "SlugRegistry", "find_headings", "render_toc", "slugify", "update"]
