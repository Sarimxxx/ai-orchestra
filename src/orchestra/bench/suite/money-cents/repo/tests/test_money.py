from billing.money import to_cents


def test_whole_amount():
    assert to_cents("2") == 200
