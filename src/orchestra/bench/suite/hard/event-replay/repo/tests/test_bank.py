import pytest

from bank import Bank, BankError


def test_basic_flow():
    bank = Bank()
    bank.open("a", "ann")
    bank.open("b", "bob")
    bank.deposit("a", 100)
    bank.transfer("a", "b", 30)
    bank.withdraw("b", 10)
    assert bank.balance("a") == 70
    assert bank.balance("b") == 20
    assert bank.account("b").recent == [30, -10]


def test_rules():
    bank = Bank()
    bank.open("a", "ann")
    with pytest.raises(BankError, match="insufficient"):
        bank.withdraw("a", 1)
    with pytest.raises(BankError, match="positive"):
        bank.deposit("a", 0)
    bank.close("a")
    with pytest.raises(BankError, match="closed"):
        bank.deposit("a", 5)


def test_recent_keeps_five():
    bank = Bank()
    bank.open("a", "ann")
    for amount in range(1, 8):
        bank.deposit("a", amount)
    assert bank.account("a").recent == [3, 4, 5, 6, 7]


def test_restore_without_snapshots():
    bank = Bank(snapshot_every=1000)
    bank.open("a", "ann")
    bank.deposit("a", 40)
    restored = Bank.restore(bank.events, bank.snapshots)
    assert restored.balance("a") == 40
