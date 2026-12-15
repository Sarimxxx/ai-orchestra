from datetime import timedelta

from timeparse.units import UNITS


def format_duration(delta: timedelta) -> str:
    if delta < timedelta(0) or delta.microseconds:
        raise ValueError("only whole, non-negative durations")
    remaining = int(delta.total_seconds())
    parts = []
    for unit, size in UNITS.items():
        count, remaining = divmod(remaining, size)
        if count:
            parts.append(f"{count}{unit}")
    return "".join(parts) or "0s"
