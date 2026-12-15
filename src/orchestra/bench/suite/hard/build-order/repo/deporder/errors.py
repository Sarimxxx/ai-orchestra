from __future__ import annotations


class DepOrderError(ValueError):
    """Base class of every error deporder raises on bad input."""


class ParseError(DepOrderError):
    def __init__(self, line: int, reason: str, source: str = "<string>") -> None:
        super().__init__(f"{source}:{line}: {reason}")
        self.line = line
        self.reason = reason
        self.source = source


class CycleError(DepOrderError):
    def __init__(self, cycle: list[str]) -> None:
        path = " -> ".join([*cycle, cycle[0]])
        super().__init__(f"dependency cycle: {path}")
        self.cycle = cycle
