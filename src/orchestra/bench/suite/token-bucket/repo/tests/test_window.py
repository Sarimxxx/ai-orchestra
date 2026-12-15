from throttle import FixedWindow


def test_limit_per_window():
    now = [0.0]
    window = FixedWindow(2, 10, clock=lambda: now[0])
    assert window.try_acquire()
    assert window.try_acquire()
    assert not window.try_acquire()
    now[0] = 10.0
    assert window.try_acquire()
