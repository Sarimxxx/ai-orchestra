"""Snapshots of the projection (README.md, "Snapshots")."""

from __future__ import annotations

import copy
from dataclasses import dataclass

from bank.projection import Projection


@dataclass(frozen=True)
class Snapshot:
    seq: int
    projection: Projection


class SnapshotStore:
    def __init__(self) -> None:
        self._snapshots: list[Snapshot] = []

    def save(self, projection: Projection) -> Snapshot:
        # A deep copy: the live projection (and its lists) keeps changing.
        snapshot = Snapshot(projection.seq, copy.deepcopy(projection))
        self._snapshots.append(snapshot)
        return snapshot

    def latest(self) -> Snapshot | None:
        return self._snapshots[-1] if self._snapshots else None

    def all(self) -> list[Snapshot]:
        return list(self._snapshots)
