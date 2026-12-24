from hookbox import ManualClock, WebhookEvent, WebhookReceiver


def test_basic_delivery_and_duplicate():
    seen: list[str] = []
    rec = WebhookReceiver(lambda e: seen.append(e.event_id), ManualClock())
    ev = WebhookEvent("e1", "s1", 1, {"ok": True})
    assert rec.receive(ev).status == "delivered"
    assert rec.receive(ev).status == "duplicate"
    assert seen == ["e1"]
    assert rec.stream_cursor("s1") == 2
