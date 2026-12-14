import re
from datetime import timedelta

from timeparse.units import UNITS

_PART = re.compile(r"\s*(\d+)([a-z])")


def parse_duration(text: str) -> timedelta:
    rest = text.strip().lower()
    if not rest:
        raise ValueError("empty duration")
    order = list(UNITS)
    last = -1
    seconds = 0
    position = 0
    while position < len(rest):
        match = _PART.match(rest, position)
        if match is None:
            raise ValueError(f"bad duration: {text!r}")
        unit = match.group(2)
        if unit not in UNITS or order.index(unit) <= last:
            raise ValueError(f"bad duration: {text!r}")
        last = order.index(unit)
        seconds += int(match.group(1)) * UNITS[unit]
        position = match.end()
    return timedelta(seconds=seconds)
