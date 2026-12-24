"""Half-open integer interval operations. See README.md."""

from spans.interval import Interval
from spans.ops import free_slots, merge, subtract

__all__ = ["Interval", "free_slots", "merge", "subtract"]
