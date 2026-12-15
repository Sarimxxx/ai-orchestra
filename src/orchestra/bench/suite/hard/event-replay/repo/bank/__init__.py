"""A toy event-sourced bank. See README.md."""

from bank.events import Closed, Deposited, Event, Opened, Transferred, Withdrawn
from bank.projection import AccountView, Projection
from bank.service import Bank, BankError
from bank.snapshots import Snapshot, SnapshotStore
from bank.store import EventStore

__all__ = [
    "AccountView",
    "Bank",
    "BankError",
    "Closed",
    "Deposited",
    "Event",
    "EventStore",
    "Opened",
    "Projection",
    "Snapshot",
    "SnapshotStore",
    "Transferred",
    "Withdrawn",
]
