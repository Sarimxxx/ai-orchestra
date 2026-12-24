"""Reading calibration (README.md, "Calibration")."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal


def calibrate(
    readings: Sequence[float],
    offset: float,
    scale: float,
    decimals: int = 2,
) -> list[float]:
    """Shift each reading by ``offset``, scale by ``scale``, and round half up once."""
    if decimals < 0:
        raise ValueError("decimals must be >= 0")
    dec_offset = Decimal(str(offset))
    dec_scale = Decimal(str(scale))
    quant = Decimal(10) ** (-decimals)
    results: list[float] = []
    for reading in readings:
        exact = (Decimal(str(reading)) + dec_offset) * dec_scale
        rounded = exact.quantize(quant, rounding=ROUND_HALF_UP)
        results.append(float(rounded))
    return results
