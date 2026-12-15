"""Balances projected from events."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from bank.events import Closed, Deposited, Event, Opened, Transferred, Withdrawn

RECENT = 5


@dataclass
class AccountView:
    owner: str
    balance: int = 0
    closed: bool = False
    recent: list[int] = field(default_factory=list)

    def _move(self, amount: int) -> None:
        self.balance += amount
        self.recent.append(amount)
        del self.recent[:-RECENT]


@dataclass
class Projection:
    accounts: dict[str, AccountView] = field(default_factory=dict)
    #: ``seq`` of the last event applied.
    seq: int = 0

    def apply(self, event: Event) -> None:
        if isinstance(event, Opened):
            self.accounts[event.account] = AccountView(event.owner)
        elif isinstance(event, Deposited):
            self.accounts[event.account]._move(event.amount)
        elif isinstance(event, Withdrawn):
            self.accounts[event.account]._move(-event.amount)
        elif isinstance(event, Transferred):
            self.accounts[event.source]._move(-event.amount)
            self.accounts[event.target]._move(event.amount)
        elif isinstance(event, Closed):
            self.accounts[event.account].closed = True
        else:
            raise TypeError(f"unknown event {event!r}")
        self.seq = event.seq

    def apply_all(self, events: Iterable[Event]) -> Projection:
        for event in events:
            self.apply(event)
        return self
