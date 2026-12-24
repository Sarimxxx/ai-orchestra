"""Partition three line sequences into sync and mismatch regions."""

from __future__ import annotations

from dataclasses import dataclass

from merge3.diff import match_base_indices


@dataclass(frozen=True)
class Region:
    """Contiguous slice across base, ours, and theirs classified as sync or diff."""

    kind: str  # "sync" or "diff"
    base: list[str]
    ours: list[str]
    theirs: list[str]

    def is_sync(self) -> bool:
        """Return ``True`` when all three inputs agree on unchanged base lines."""
        return self.kind == "sync"

    def is_identical_change(self) -> bool:
        """Return ``True`` when ``ours`` and ``theirs`` produced identical lines."""
        return self.ours == self.theirs

    def has_only_ours_change(self) -> bool:
        """Return ``True`` when only ``ours`` diverged from ``base``."""
        return self.theirs == self.base and self.ours != self.base

    def has_only_theirs_change(self) -> bool:
        """Return ``True`` when only ``theirs`` diverged from ``base``."""
        return self.ours == self.base and self.theirs != self.base

    def summary(self) -> str:
        """Return a compact description of region sizes for debugging."""
        return (
            f"{self.kind}(base={len(self.base)}, ours={len(self.ours)}, "
            f"theirs={len(self.theirs)})"
        )


def build_regions(base: list[str], ours: list[str], theirs: list[str]) -> list[Region]:
    """Partition ``(base, ours, theirs)`` using common unchanged base lines."""
    b_to_o = match_base_indices(base, ours)
    b_to_t = match_base_indices(base, theirs)
    anchors = sorted(i for i in b_to_o if i in b_to_t)

    regions: list[Region] = []
    b_pos = o_pos = t_pos = 0
    for anchor in anchors:
        o_idx = b_to_o[anchor]
        t_idx = b_to_t[anchor]
        if anchor > b_pos or o_idx > o_pos or t_idx > t_pos:
            regions.append(
                Region("diff", base[b_pos:anchor], ours[o_pos:o_idx], theirs[t_pos:t_idx])
            )
        regions.append(Region("sync", [base[anchor]], [ours[o_idx]], [theirs[t_idx]]))
        b_pos = anchor + 1
        o_pos = o_idx + 1
        t_pos = t_idx + 1

    if b_pos < len(base) or o_pos < len(ours) or t_pos < len(theirs):
        regions.append(Region("diff", base[b_pos:], ours[o_pos:], theirs[t_pos:]))
    return regions


def count_region_kinds(regions: list[Region]) -> dict[str, int]:
    """Count sync vs diff regions returned by :func:`build_regions`."""
    counts = {"sync": 0, "diff": 0}
    for region in regions:
        counts[region.kind] = counts.get(region.kind, 0) + 1
    return counts


def has_real_conflict(regions: list[Region]) -> bool:
    """Return ``True`` if any region represents a genuine three-way conflict."""
    for region in regions:
        if region.is_sync() or region.is_identical_change():
            continue
        if region.has_only_ours_change() or region.has_only_theirs_change():
            continue
        return True
    return False


def format_conflict_block(
    base: list[str],
    ours: list[str],
    theirs: list[str],
    *,
    ours_label: str = "ours",
    theirs_label: str = "theirs",
    base_label: str = "base",
    diff3: bool = False,
) -> list[str]:
    """Format conflict marker lines for a single conflicting region."""
    lines = [f"<<<<<<< {ours_label}", *ours]
    if diff3:
        lines.append(f"||||||| {base_label}")
        lines.extend(base)
    lines.append("=======")
    lines.extend(theirs)
    lines.append(f">>>>>>> {theirs_label}")
    return lines


def flatten_region_summaries(regions: list[Region]) -> list[str]:
    """Return diagnostic summary strings for every region in order."""
    return [region.summary() for region in regions]
