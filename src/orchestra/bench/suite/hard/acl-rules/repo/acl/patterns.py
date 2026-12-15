"""Action and resource patterns (README.md, "Patterns")."""

from __future__ import annotations

from fnmatch import fnmatchcase


def matches_action(pattern: str, action: str) -> bool:
    return pattern == "*" or pattern == action


def matches_resource(pattern: str, resource: str) -> bool:
    if pattern.endswith("/**"):
        base = pattern[:-3]
        return resource == base or resource.startswith(base + "/")
    return fnmatchcase(resource, pattern)
