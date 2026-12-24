"""Error types for rollup."""

from __future__ import annotations


class RollupError(ValueError):
    """Raised on invalid rollup settings, malformed points, or incompatible merges."""
