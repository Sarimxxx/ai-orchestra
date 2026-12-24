import pytest

from hookbox import (
    ManualClock,
    PayloadConflictError,
    ReentrancyError,
    SequenceConflictError,
    WebhookEvent,
    WebhookReceiver,
)


# README.md: "An event is recorded in the deduplication cache only when the handler succeeds. A failed delivery never starts the dedup TTL."
def test_failed_event_is_not_deduplicated_and_retries_via_retry_failed():
    calls = {"n": 0}
    delivered: list[str] = []

    def handler(ev: WebhookEvent) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("transient")
        delivered.append(ev.event_id)

    rec = WebhookReceiver(handler, ManualClock(0.0), max_attempts=3)
    res1 = rec.receive(WebhookEvent("e1", "s1", 1, {"v": 1}))
    assert res1.status == "failed"
    assert rec.stream_cursor("s1") == 1
    res2 = rec.retry_failed("s1")
    assert res2.status == "delivered"
    assert res2.delivered_ids == ("e1",)
    assert delivered == ["e1"]
    assert rec.stream_cursor("s1") == 2


# README.md: "A processed event remains in the deduplication cache while clock.now < processed_at + dedup_ttl. At clock.now >= processed_at + dedup_ttl, the cache entry expires."
def test_dedup_ttl_starts_at_success_and_expires_inclusively():
    clock = ManualClock(0.0)
    rec = WebhookReceiver(lambda e: None, clock, dedup_ttl=100.0)
    ev = WebhookEvent("e1", "s1", 1, {"a": 1})
    rec.receive(ev)
    clock.advance(99.0)
    assert rec.receive(ev).status == "duplicate"
    clock.advance(1.0)
    # Expired from dedup cache; seq 1 < cursor 2 so now stale.
    assert rec.receive(ev).status == "stale"


# README.md: "If any of (stream_id, seq, payload) differs, raise PayloadConflictError (even if event.seq < stream_cursor(stream_id))."
def test_payload_conflict_checked_before_stale():
    rec = WebhookReceiver(lambda e: None, ManualClock(0.0))
    rec.receive(WebhookEvent("e1", "s1", 1, {"flag": True}))
    with pytest.raises(PayloadConflictError):
        rec.receive(WebhookEvent("e1", "s1", 1, {"flag": 1}))


# README.md: "If event.seq > expected: ... Store event in the stream buffer and return DeliveryResult('buffered', ())."
def test_out_of_order_events_buffer_and_drain_in_order():
    delivered: list[str] = []
    rec = WebhookReceiver(lambda e: delivered.append(e.event_id), ManualClock(0.0))
    assert rec.receive(WebhookEvent("e3", "s1", 3, {})).status == "buffered"
    assert rec.receive(WebhookEvent("e2", "s1", 2, {})).status == "buffered"
    assert delivered == []
    res = rec.receive(WebhookEvent("e1", "s1", 1, {}))
    assert res.status == "delivered"
    assert res.delivered_ids == ("e1", "e2", "e3")
    assert delivered == ["e1", "e2", "e3"]
    assert rec.stream_cursor("s1") == 4


# README.md: "If another buffered event with a different event_id already occupies (stream_id, event.seq), raise SequenceConflictError."
def test_duplicate_buffered_seq_with_different_id_raises():
    rec = WebhookReceiver(lambda e: None, ManualClock(0.0))
    rec.receive(WebhookEvent("e2", "s1", 2, {"a": 1}))
    with pytest.raises(SequenceConflictError):
        rec.receive(WebhookEvent("e2b", "s1", 2, {"a": 2}))


# README.md: "If a drained event fails mid-drain, stop draining immediately and return DeliveryResult('failed' | 'dead_lettered', tuple(delivered_so_far), error=str(exc))."
def test_mid_drain_failure_stops_and_preserves_later_buffer():
    delivered: list[str] = []
    fail_e2 = {"on": True}

    def handler(ev: WebhookEvent) -> None:
        if ev.event_id == "e2" and fail_e2["on"]:
            raise RuntimeError("e2 failed")
        delivered.append(ev.event_id)

    rec = WebhookReceiver(handler, ManualClock(0.0), max_attempts=3)
    rec.receive(WebhookEvent("e2", "s1", 2, {}))
    rec.receive(WebhookEvent("e3", "s1", 3, {}))
    res = rec.receive(WebhookEvent("e1", "s1", 1, {}))
    assert res.status == "failed"
    assert res.delivered_ids == ("e1",)
    assert rec.stream_cursor("s1") == 2
    fail_e2["on"] = False
    res2 = rec.retry_failed("s1")
    assert res2.status == "delivered"
    assert res2.delivered_ids == ("e2", "e3")


# README.md: "If attempts >= max_attempts: move event to the DLQ ... If advance_on_dlq=False, keep stream_cursor blocked at event.seq until skip_dead_letter(stream_id) or replay_dlq(event_id) is called"
def test_dlq_blocks_until_skip_or_replay():
    delivered: list[str] = []
    fail = {"on": True}

    def handler(ev: WebhookEvent) -> None:
        if ev.event_id == "e1" and fail["on"]:
            raise RuntimeError("bad")
        delivered.append(ev.event_id)

    rec = WebhookReceiver(handler, ManualClock(0.0), max_attempts=2, advance_on_dlq=False)
    rec.receive(WebhookEvent("e2", "s1", 2, {}))
    assert rec.receive(WebhookEvent("e1", "s1", 1, {})).status == "failed"
    assert rec.retry_failed("s1").status == "dead_lettered"
    assert [e.event_id for e in rec.dlq("s1")] == ["e1"]
    assert delivered == []

    fail["on"] = False
    res = rec.replay_dlq("e1")
    assert res.status == "delivered"
    assert res.delivered_ids == ("e1", "e2")
    assert rec.dlq("s1") == []


# README.md: "If advance_on_dlq=True, advance stream_cursor to event.seq + 1, drain consecutive buffered events"
def test_advance_on_dlq_drains_buffer():
    delivered: list[str] = []

    def handler(ev: WebhookEvent) -> None:
        if ev.event_id == "e1":
            raise RuntimeError("poison")
        delivered.append(ev.event_id)

    rec = WebhookReceiver(handler, ManualClock(0.0), max_attempts=1, advance_on_dlq=True)
    rec.receive(WebhookEvent("e2", "s1", 2, {}))
    res = rec.receive(WebhookEvent("e1", "s1", 1, {}))
    assert res.status == "dead_lettered"
    assert res.delivered_ids == ("e2",)
    assert delivered == ["e2"]
    assert rec.stream_cursor("s1") == 3


# README.md: "If receive(event) is called for a stream_id whose handler is currently executing on the same receiver, raise ReentrancyError immediately without modifying stream state."
def test_reentrant_receive_on_same_stream_raises():
    rec_holder: list[WebhookReceiver] = []
    caught: list[Exception] = []

    def handler(ev: WebhookEvent) -> None:
        if ev.event_id == "e1":
            try:
                rec_holder[0].receive(WebhookEvent("e2", "s1", 2, {}))
            except ReentrancyError as exc:
                caught.append(exc)

    rec = WebhookReceiver(handler, ManualClock(0.0))
    rec_holder.append(rec)
    res = rec.receive(WebhookEvent("e1", "s1", 1, {}))
    assert res.status == "delivered"
    assert len(caught) == 1
    assert rec.stream_cursor("s1") == 2


# README.md: "If another event with a different event_id blocks the stream at expected (pending retry, or in the DLQ), raise SequenceConflictError: only the recovery methods of rule 6 move a blocked stream."
def test_another_event_cannot_take_the_place_of_a_blocking_one():
    def handler(ev: WebhookEvent) -> None:
        if ev.event_id == "e1":
            raise RuntimeError("bad")

    rec = WebhookReceiver(handler, ManualClock(0.0), max_attempts=2)
    assert rec.receive(WebhookEvent("e1", "s1", 1, {})).status == "failed"
    with pytest.raises(SequenceConflictError):
        rec.receive(WebhookEvent("other", "s1", 1, {}))
    assert rec.retry_failed("s1").status == "dead_lettered"
    with pytest.raises(SequenceConflictError):
        rec.receive(WebhookEvent("other", "s1", 1, {}))
    assert rec.stream_cursor("s1") == 1
    assert rec.skip_dead_letter("s1").status == "delivered"
    assert rec.stream_cursor("s1") == 2
