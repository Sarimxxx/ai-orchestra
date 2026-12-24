"""LCS length and minimal edit script (README.md, "Requirements")."""

from __future__ import annotations

from collections.abc import Sequence

Op = tuple[str, str]


def _dp_table(old: Sequence[str], new: Sequence[str]) -> list[list[int]]:
    n, m = len(old), len(new)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if old[i] == new[j]:
                dp[i][j] = 1 + dp[i + 1][j + 1]
            else:
                dp[i][j] = dp[i + 1][j] if dp[i + 1][j] >= dp[i][j + 1] else dp[i][j + 1]
    return dp


def _trim(old: Sequence[str], new: Sequence[str]) -> tuple[int, int]:
    limit = min(len(old), len(new))
    pre = 0
    while pre < limit and old[pre] == new[pre]:
        pre += 1
    suf = 0
    while suf < limit - pre and old[len(old) - 1 - suf] == new[len(new) - 1 - suf]:
        suf += 1
    return pre, suf


def lcs_length(old: Sequence[str], new: Sequence[str]) -> int:
    pre, suf = _trim(old, new)
    return pre + suf + _dp_table(old[pre : len(old) - suf], new[pre : len(new) - suf])[0][0]


def diff_lines(old: Sequence[str], new: Sequence[str]) -> list[Op]:
    pre, suf = _trim(old, new)
    old_t, new_t = old[pre : len(old) - suf], new[pre : len(new) - suf]
    dp = _dp_table(old_t, new_t)
    ops: list[Op] = [("equal", line) for line in old[:pre]]
    i = j = 0
    while i < len(old_t) and j < len(new_t):
        if old_t[i] == new_t[j]:
            ops.append(("equal", old_t[i]))
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            ops.append(("delete", old_t[i]))
            i += 1
        else:
            ops.append(("insert", new_t[j]))
            j += 1
    ops.extend(("delete", line) for line in old_t[i:])
    ops.extend(("insert", line) for line in new_t[j:])
    ops.extend(("equal", line) for line in old[len(old) - suf :])
    return ops
