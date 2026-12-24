"""Version range parsing and matching (README.md, "Ranges")."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from vermatch.version import Version, parse_version


@dataclass(frozen=True)
class Comparator:
    op: str
    version: Version

    def matches(self, candidate: Version) -> bool:
        if self.op == "=":
            return candidate == self.version
        if self.op == ">":
            return candidate > self.version
        if self.op == ">=":
            return candidate >= self.version
        if self.op == "<":
            return candidate < self.version
        if self.op == "<=":
            return candidate <= self.version
        raise ValueError(f"unknown operator: {self.op!r}")


def _expand_token(token: str) -> list[Comparator]:
    if token.startswith("^"):
        v = parse_version(token[1:])
        if v.major > 0:
            upper = Version(v.major + 1, 0, 0)
        elif v.minor > 0:
            upper = Version(0, v.minor + 1, 0)
        else:
            upper = Version(0, 0, v.patch + 1)
        return [Comparator(">=", v), Comparator("<", upper)]
    if token.startswith("~"):
        v = parse_version(token[1:])
        upper = Version(v.major, v.minor + 1, 0)
        return [Comparator(">=", v), Comparator("<", upper)]
    for op in (">=", "<=", ">", "<", "="):
        if token.startswith(op):
            return [Comparator(op, parse_version(token[len(op) :]))]
    return [Comparator("=", parse_version(token))]


def _parse_set(text: str) -> list[Comparator]:
    comparators: list[Comparator] = []
    for token in text.split():
        comparators.extend(_expand_token(token))
    if not comparators:
        raise ValueError("empty comparator set")
    return comparators


def _matches_set(candidate: Version, comparators: list[Comparator]) -> bool:
    if candidate.is_prerelease:
        allowed = any(
            comp.version.is_prerelease and comp.version.core == candidate.core
            for comp in comparators
        )
        if not allowed:
            return False
    return all(comp.matches(candidate) for comp in comparators)


def satisfies(version: str, range_expr: str) -> bool:
    candidate = parse_version(version)
    sets = [_parse_set(part) for part in range_expr.split("||")]
    return any(_matches_set(candidate, comps) for comps in sets)


def max_satisfying(versions: Iterable[str], range_expr: str) -> str | None:
    best_text: str | None = None
    best_ver: Version | None = None
    for text in versions:
        if satisfies(text, range_expr):
            ver = parse_version(text)
            if best_ver is None or ver > best_ver:
                best_ver = ver
                best_text = text
    return best_text
