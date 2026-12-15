import copy

import pytest

from bank import Bank


def activity(bank, steps=23):
    bank.open("a", "ann")
    bank.open("b", "bob")
    bank.open("c", "cid")
    for i in range(steps):
        bank.deposit("a", 10 + i)
        if i % 3 == 0:
            bank.transfer("a", "b", 5)
        if i % 4 == 1:
            bank.withdraw("a", 3)
        if i % 5 == 2:
            bank.transfer("b", "c", 2)


def state(bank):
    return {
        name: (view.owner, view.balance, view.closed, list(view.recent))
        for name, view in bank.projection.accounts.items()
    }, bank.projection.seq


@pytest.mark.parametrize("every", [1, 2, 3, 5, 7, 10, 1000])
def test_restore_equals_the_original(every):
    bank = Bank(snapshot_every=every)
    activity(bank)
    restored = Bank.restore(bank.events, bank.snapshots, snapshot_every=every)
    assert state(restored) == state(bank)


@pytest.mark.parametrize("every", [1, 4, 6])
def test_restore_equals_a_full_replay(every):
    bank = Bank(snapshot_every=every)
    activity(bank)
    replayed = Bank.restore(bank.events, type(bank.snapshots)(), snapshot_every=every)
    assert state(Bank.restore(bank.events, bank.snapshots, every)) == state(replayed)


def test_snapshots_never_change():
    bank = Bank(snapshot_every=5)
    activity(bank, steps=4)
    taken = [(s.seq, copy.deepcopy(s.projection)) for s in bank.snapshots.all()]
    assert taken
    activity_more = [("a", 7), ("b", 1), ("a", 9)]
    for name, amount in activity_more * 3:
        bank.deposit(name, amount)
    for (seq, before), snapshot in zip(taken, bank.snapshots.all()):
        assert snapshot.seq == seq
        assert snapshot.projection == before
        assert snapshot.projection.seq == seq


def test_snapshot_reflects_exactly_its_events():
    bank = Bank(snapshot_every=4)
    bank.open("a", "ann")
    for amount in (1, 2, 3, 4, 5, 6, 7):
        bank.deposit("a", amount)
    first = bank.snapshots.all()[0]
    assert first.seq == 4
    assert first.projection.accounts["a"].balance == 1 + 2 + 3
    assert first.projection.accounts["a"].recent == [1, 2, 3]


def test_restoring_does_not_touch_the_snapshots_and_can_be_repeated():
    bank = Bank(snapshot_every=3)
    activity(bank, steps=5)
    saved = [copy.deepcopy(s.projection) for s in bank.snapshots.all()]
    first = Bank.restore(bank.events, bank.snapshots, 3)
    expected = state(first)
    for _ in range(4):
        first.deposit("c", 50)
    for before, snapshot in zip(saved, bank.snapshots.all()):
        assert snapshot.projection == before
    first_state = state(first)
    second = Bank.restore(bank.events, bank.snapshots, 3)
    assert state(second) == first_state
    assert first_state != expected


def test_restored_bank_keeps_working():
    bank = Bank(snapshot_every=2)
    activity(bank, steps=3)
    restored = Bank.restore(bank.events, bank.snapshots, 2)
    before = restored.balance("a")
    restored.withdraw("a", 1)
    assert restored.balance("a") == before - 1
    assert restored.events.last_seq == restored.projection.seq
