"""An append-only, in-memory event store."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from bank.events import Event


class EventStore:
    def __init__(self, events: Iterable[Event] = ()) -> None:
        self._events: list[Event] = []
        for event in events:
            if event.seq != len(self._events) + 1:
                raise ValueError(f"expected seq {len(self._events) + 1}, got {event.seq}")
            self._events.append(event)

    def append(self, event: Event) -> Event:
        stored = replace(event, seq=len(self._events) + 1)
        self._events.append(stored)
        return stored

    def read(self, after: int = 0) -> list[Event]:
        """Events with ``seq > after``, in order."""
        return [event for event in self._events if event.seq > after]

    @property
    def last_seq(self) -> int:
        return len(self._events)

    def __len__(self) -> int:
        return len(self._events)
