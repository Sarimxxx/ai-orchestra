"""Events. ``seq`` is 0 until the store assigns it."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    seq: int = 0


@dataclass(frozen=True)
class Opened(Event):
    account: str = ""
    owner: str = ""


@dataclass(frozen=True)
class Deposited(Event):
    account: str = ""
    amount: int = 0


@dataclass(frozen=True)
class Withdrawn(Event):
    account: str = ""
    amount: int = 0


@dataclass(frozen=True)
class Transferred(Event):
    source: str = ""
    target: str = ""
    amount: int = 0


@dataclass(frozen=True)
class Closed(Event):
    account: str = ""
