"""The bank: validates commands, records events, keeps the projection current."""

from __future__ import annotations

import copy

from bank.events import Closed, Deposited, Event, Opened, Transferred, Withdrawn
from bank.projection import AccountView, Projection
from bank.snapshots import SnapshotStore
from bank.store import EventStore


class BankError(ValueError):
    pass


class Bank:
    def __init__(self, snapshot_every: int = 100) -> None:
        if snapshot_every <= 0:
            raise ValueError("snapshot_every must be positive")
        self.snapshot_every = snapshot_every
        self.events = EventStore()
        self.snapshots = SnapshotStore()
        self.projection = Projection()

    # ------------------------------------------------------------------ queries
    def account(self, account: str) -> AccountView:
        try:
            return self.projection.accounts[account]
        except KeyError:
            raise BankError(f"no account {account!r}") from None

    def balance(self, account: str) -> int:
        return self.account(account).balance

    # ----------------------------------------------------------------- commands
    def _record(self, event: Event) -> None:
        stored = self.events.append(event)
        self.projection.apply(stored)
        if stored.seq % self.snapshot_every == 0:
            self.snapshots.save(self.projection)

    def _open_account(self, account: str) -> AccountView:
        view = self.account(account)
        if view.closed:
            raise BankError(f"account {account!r} is closed")
        return view

    @staticmethod
    def _check_amount(amount: int) -> None:
        if not isinstance(amount, int) or amount <= 0:
            raise BankError("amounts are positive whole numbers")

    def open(self, account: str, owner: str) -> None:
        if account in self.projection.accounts:
            raise BankError(f"account {account!r} exists")
        self._record(Opened(account=account, owner=owner))

    def deposit(self, account: str, amount: int) -> None:
        self._check_amount(amount)
        self._open_account(account)
        self._record(Deposited(account=account, amount=amount))

    def withdraw(self, account: str, amount: int) -> None:
        self._check_amount(amount)
        if self._open_account(account).balance < amount:
            raise BankError("insufficient funds")
        self._record(Withdrawn(account=account, amount=amount))

    def transfer(self, source: str, target: str, amount: int) -> None:
        self._check_amount(amount)
        if source == target:
            raise BankError("source and target are the same account")
        if self._open_account(source).balance < amount:
            raise BankError("insufficient funds")
        self._open_account(target)
        self._record(Transferred(source=source, target=target, amount=amount))

    def close(self, account: str) -> None:
        if self._open_account(account).balance != 0:
            raise BankError("only an empty account can be closed")
        self._record(Closed(account=account))

    # ------------------------------------------------------------------ restore
    @classmethod
    def restore(
        cls, events: EventStore, snapshots: SnapshotStore, snapshot_every: int = 100
    ) -> Bank:
        bank = cls(snapshot_every)
        bank.events = events
        bank.snapshots = snapshots
        latest = snapshots.latest()
        if latest is None:
            bank.projection = Projection().apply_all(events.read())
        else:
            bank.projection = copy.deepcopy(latest.projection)
            bank.projection.apply_all(events.read(after=latest.seq))
        return bank
