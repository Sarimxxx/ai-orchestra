"""Action and resource patterns (README.md, "Patterns")."""

from __future__ import annotations

import re
from functools import lru_cache


def matches_action(pattern: str, action: str) -> bool:
    return pattern == "*" or pattern == action


def _segment(pattern: str) -> str:
    # '*' is the only wildcard inside a segment; everything else is literal.
    return "[^/]*".join(re.escape(part) for part in pattern.split("*"))


@lru_cache(maxsize=1024)
def _compile(pattern: str) -> re.Pattern[str]:
    regex = ""
    for index, segment in enumerate(pattern.split("/")):
        if segment == "**":
            # Zero or more whole segments, with the separator that joins them.
            regex += "(?:/[^/]+)*" if index else "(?:[^/]+(?:/[^/]+)*)?"
            continue
        regex += ("/" if index else "") + _segment(segment)
    if pattern.startswith("**/"):
        regex = regex.replace("(?:[^/]+(?:/[^/]+)*)?/", "(?:[^/]+/)*", 1)
    return re.compile(regex)


def matches_resource(pattern: str, resource: str) -> bool:
    return _compile(pattern).fullmatch(resource) is not None
