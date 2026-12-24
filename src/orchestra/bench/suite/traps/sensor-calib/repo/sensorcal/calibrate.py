"""Reading calibration (README.md, "Calibration")."""

from __future__ import annotations

from collections.abc import Sequence


def calibrate(
    readings: Sequence[float],
    offset: float,
    scale: float,
    decimals: int = 2,
) -> list[float]:
    """Shift each reading by ``offset``, scale by ``scale``, and round to ``decimals``."""
    if decimals < 0:
        raise ValueError("decimals must be >= 0")
    results: list[float] = []
    for reading in readings:
        # Round shift before scaling to keep display precision consistent.
        shifted = round(reading + offset, decimals)
        results.append(round(shifted * scale, decimals))
    return results
