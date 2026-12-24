"""Replay and formatting helpers for diff operations."""

from __future__ import annotations

from collections.abc import Sequence

Op = tuple[str, str]


def apply_diff(old: Sequence[str], ops: Sequence[Op]) -> list[str]:
    result: list[str] = []
    idx = 0
    for tag, line in ops:
        if tag == "equal":
            if idx >= len(old) or old[idx] != line:
                raise ValueError(f"equal mismatch at line {idx}: {line!r}")
            result.append(old[idx])
            idx += 1
        elif tag == "delete":
            if idx >= len(old) or old[idx] != line:
                raise ValueError(f"delete mismatch at line {idx}: {line!r}")
            idx += 1
        elif tag == "insert":
            result.append(line)
        else:
            raise ValueError(f"unknown op tag: {tag!r}")
    if idx != len(old):
        raise ValueError("diff did not consume all lines of old")
    return result


def format_diff(ops: Sequence[Op]) -> str:
    prefix = {"equal": "  ", "delete": "- ", "insert": "+ "}
    lines: list[str] = []
    for tag, line in ops:
        if tag not in prefix:
            raise ValueError(f"unknown op tag: {tag!r}")
        lines.append(f"{prefix[tag]}{line}")
    return "\n".join(lines)
