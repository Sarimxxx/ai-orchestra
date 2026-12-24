"""Three-way merge entry point."""

from __future__ import annotations

from dataclasses import dataclass

from merge3.newlines import split_lines_simple
from merge3.regions import build_regions


@dataclass(frozen=True)
class Conflict:
    start_line: int
    base: list[str]
    ours: list[str]
    theirs: list[str]


@dataclass(frozen=True)
class MergeResult:
    text: str
    has_conflicts: bool
    conflicts: list[Conflict]
    eol: str


def merge3(
    base: str,
    ours: str,
    theirs: str,
    *,
    ours_label: str = "ours",
    theirs_label: str = "theirs",
    base_label: str = "base",
    diff3: bool = False,
    favor: str | None = None,
) -> MergeResult:
    """Three-way line merge (README.md)."""
    b_lines = split_lines_simple(base)
    o_lines = split_lines_simple(ours)
    t_lines = split_lines_simple(theirs)

    regions = build_regions(b_lines, o_lines, t_lines)
    out: list[str] = []
    conflicts: list[Conflict] = []
    base_line_cursor = 1

    for region in regions:
        if region.kind == "sync":
            out.extend(region.base)
            base_line_cursor += len(region.base)
        elif region.ours == region.base:
            out.extend(region.theirs)
            base_line_cursor += len(region.base)
        elif region.theirs == region.base:
            out.extend(region.ours)
            base_line_cursor += len(region.base)
        else:
            conflicts.append(
                Conflict(
                    start_line=base_line_cursor,
                    base=list(region.base),
                    ours=list(region.ours),
                    theirs=list(region.theirs),
                )
            )
            out.append(f"<<<<<<< {ours_label}")
            out.extend(region.ours)
            out.append("=======")
            out.extend(region.theirs)
            out.append(f">>>>>>> {theirs_label}")
            base_line_cursor += len(region.base)

    return MergeResult(
        text="\n".join(out),
        has_conflicts=bool(conflicts),
        conflicts=conflicts,
        eol="\n",
    )
