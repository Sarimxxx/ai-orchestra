"""Three-way merge entry point."""

from __future__ import annotations

from dataclasses import dataclass

from merge3.errors import MergeError
from merge3.newlines import choose_output_eol, choose_trailing_newline, split_preserving_eol
from merge3.regions import build_regions

_VALID_FAVOR = (None, "ours", "theirs")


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
    if favor not in _VALID_FAVOR:
        raise MergeError(f"invalid favor option: {favor!r}")

    b_lines, b_eol, b_nl = split_preserving_eol(base)
    o_lines, o_eol, o_nl = split_preserving_eol(ours)
    t_lines, t_eol, t_nl = split_preserving_eol(theirs)

    eol = choose_output_eol(b_eol, o_eol, t_eol)
    out_nl = choose_trailing_newline(b_nl, o_nl, t_nl)

    regions = build_regions(b_lines, o_lines, t_lines)
    out: list[str] = []
    conflicts: list[Conflict] = []

    for region in regions:
        if region.kind == "sync":
            out.extend(region.base)
        elif region.ours == region.theirs:
            out.extend(region.ours)
        elif region.ours == region.base:
            out.extend(region.theirs)
        elif region.theirs == region.base:
            out.extend(region.ours)
        elif favor == "ours":
            out.extend(region.ours)
        elif favor == "theirs":
            out.extend(region.theirs)
        else:
            start_line = len(out) + 1
            conflicts.append(
                Conflict(
                    start_line=start_line,
                    base=list(region.base),
                    ours=list(region.ours),
                    theirs=list(region.theirs),
                )
            )
            out.append(f"<<<<<<< {ours_label}")
            out.extend(region.ours)
            if diff3:
                out.append(f"||||||| {base_label}")
                out.extend(region.base)
            out.append("=======")
            out.extend(region.theirs)
            out.append(f">>>>>>> {theirs_label}")

    text = "" if not out else eol.join(out) + (eol if out_nl else "")
    return MergeResult(
        text=text,
        has_conflicts=bool(conflicts),
        conflicts=conflicts,
        eol=eol,
    )
