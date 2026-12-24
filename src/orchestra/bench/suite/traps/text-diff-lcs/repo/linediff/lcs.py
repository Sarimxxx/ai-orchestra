"""LCS length and minimal edit script (README.md, "Requirements")."""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache

Op = tuple[str, str]


def _lcs_solver(old_t: tuple[str, ...], new_t: tuple[str, ...]):
    @lru_cache(maxsize=None)
    def solve(i: int, j: int) -> int:
        if i == len(old_t) or j == len(new_t):
            return 0
        if old_t[i] == new_t[j]:
            return 1 + solve(i + 1, j + 1)
        return max(solve(i + 1, j), solve(i, j + 1))

    return solve


def lcs_length(old: Sequence[str], new: Sequence[str]) -> int:
    old_t, new_t = tuple(old), tuple(new)
    return _lcs_solver(old_t, new_t)(0, 0)


def diff_lines(old: Sequence[str], new: Sequence[str]) -> list[Op]:
    old_t, new_t = tuple(old), tuple(new)
    solve = _lcs_solver(old_t, new_t)
    ops: list[Op] = []
    i = j = 0
    while i < len(old_t) and j < len(new_t):
        if old_t[i] == new_t[j]:
            ops.append(("equal", old_t[i]))
            i += 1
            j += 1
        elif solve(i + 1, j) >= solve(i, j + 1):
            ops.append(("delete", old_t[i]))
            i += 1
        else:
            ops.append(("insert", new_t[j]))
            j += 1
    ops.extend(("delete", line) for line in old_t[i:])
    ops.extend(("insert", line) for line in new_t[j:])
    return ops
