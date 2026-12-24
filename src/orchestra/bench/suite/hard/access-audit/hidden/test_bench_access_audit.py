import json

import pytest

from auditlog import (
    REDACTED,
    AuditError,
    AuditLog,
    canonical_hash,
    compute_entry_hash,
    compute_pii_hash,
)


# README.md: "Hashes use canonical JSON (json.dumps(obj, sort_keys=True, separators=(",", ":"))) encoded as UTF-8, hashed with SHA-256 hex digest."
def test_canonical_json_hash_independent_of_key_order():
    h1 = compute_pii_hash("ops", "alice", {"b": 2, "a": 1})
    h2 = compute_pii_hash("ops", "alice", {"a": 1, "b": 2})
    expected = canonical_hash({"actor": "ops", "subject": "alice", "metadata": {"a": 1, "b": 2}})
    assert h1 == h2 == expected


# README.md: "entry_hash: canonical SHA-256 of {"seq": seq, "timestamp": timestamp, "action": action, "resource": resource, "prev_hash": prev_hash, "pii_hash": pii_hash}."
def test_entry_hash_matches_canonical_envelope():
    log = AuditLog()
    entry = log.append("ops", "alice", "read", "/secret", {"ip": "1.2.3.4"}, timestamp=42)
    expected = compute_entry_hash(
        seq=entry.seq,
        timestamp=entry.timestamp,
        action=entry.action,
        resource=entry.resource,
        prev_hash=entry.prev_hash,
        pii_hash=entry.pii_hash,
    )
    assert entry.entry_hash == expected


# README.md: "append deep-copies metadata (default {}) so later mutation of the caller's dict or nested values cannot alter stored entries."
def test_append_deep_copies_nested_metadata():
    meta = {"tags": ["a"], "nested": {"role": "user"}}
    log = AuditLog()
    entry = log.append("ops", "alice", "read", "/r", meta, timestamp=1)
    meta["tags"].append("mutated")
    meta["nested"]["role"] = "admin"
    assert log.entries[0].metadata == {"tags": ["a"], "nested": {"role": "user"}}
    assert entry.metadata == {"tags": ["a"], "nested": {"role": "user"}}
    assert log.verify() == []


# README.md: "redacted is NOT part of entry_hash so erasing personal data never breaks the chain."
def test_redaction_preserves_chain_and_hashes():
    log = AuditLog()
    e1 = log.append("admin", "alice", "read", "/doc/1", {"email": "a@x.test"}, timestamp=1)
    e2 = log.append("admin", "bob", "read", "/doc/2", {"email": "b@x.test"}, timestamp=2)
    result = log.redact_subject("alice", reason="gdpr", actor="dpo", timestamp=3)
    assert result.count == 1
    entries = log.entries
    assert entries[0].redacted is True
    assert entries[0].subject == REDACTED
    assert entries[0].actor == "admin"
    assert entries[0].metadata == {}
    assert entries[0].pii_hash == e1.pii_hash
    assert entries[0].entry_hash == e1.entry_hash
    assert entries[1].entry_hash == e2.entry_hash
    assert entries[1].redacted is False
    assert log.verify() == []


# README.md: "Find every non-redacted entry where entry.subject == subject or entry.actor == subject."
def test_redact_subject_erases_entries_where_subject_is_actor():
    log = AuditLog()
    log.append("alice", "bob", "share", "/file/1", {"note": "hi"}, timestamp=1)
    log.append("bob", "alice", "view", "/file/1", {"ip": "10.0.0.2"}, timestamp=2)
    log.append("alice", "alice", "login", "/auth", {"ua": "cli"}, timestamp=3)
    log.append("carol", "dave", "read", "/file/2", {"ok": True}, timestamp=4)
    res = log.redact_subject("alice", reason="right to erasure", actor="dpo", timestamp=5)
    assert res.count == 3
    entries = log.entries
    assert (entries[0].actor, entries[0].subject, entries[0].metadata) == (REDACTED, "bob", {})
    assert (entries[1].actor, entries[1].subject, entries[1].metadata) == ("bob", REDACTED, {})
    assert (entries[2].actor, entries[2].subject, entries[2].metadata) == (REDACTED, REDACTED, {})
    assert (entries[3].actor, entries[3].subject, entries[3].redacted) == ("carol", "dave", False)
    assert log.verify() == []


# README.md: "resource = f\"subject:{canonical_hash({'subject': subject})[:16]}\" (never the raw subject)"
# README.md: "actor = \"[REDACTED]\" if actor == subject else actor (self-erasure must not reintroduce the erased identifier)"
def test_erasure_entry_does_not_leak_raw_subject_including_self_erasure():
    log = AuditLog()
    log.append("alice", "alice", "read", "/me", {"k": "v"}, timestamp=1)
    res = log.redact_subject("alice", reason="self request", actor="alice", timestamp=2)
    erasure = res.erasure_entry
    assert erasure.action == "erasure"
    assert erasure.redacted is False
    assert erasure.subject == REDACTED
    assert erasure.actor == REDACTED
    assert erasure.resource == f"subject:{canonical_hash({'subject': 'alice'})[:16]}"
    assert "alice" not in erasure.resource
    assert erasure.metadata == {"reason": "self request", "count": 1}
    assert log.verify() == []


# README.md: "Validate before mutating anything: subject, actor, and reason must be non-empty strings after .strip(), and subject must not equal \"[REDACTED]\"."
def test_redact_validation_is_atomic_on_error():
    log = AuditLog()
    log.append("admin", "alice", "read", "/doc", {"ip": "1.1.1.1"}, timestamp=1)
    before = log.export_jsonl()
    for bad_subject, bad_reason, bad_actor in [
        ("alice", "   ", "dpo"),
        ("alice", "gdpr", ""),
        ("  ", "gdpr", "dpo"),
        (REDACTED, "gdpr", "dpo"),
    ]:
        with pytest.raises(AuditError):
            log.redact_subject(bad_subject, reason=bad_reason, actor=bad_actor, timestamp=2)
        assert log.export_jsonl() == before


# README.md: "Calling redact_subject a second time for the same subject is safe: already-redacted entries are not touched again, so count is 0, and a new erasure record is appended."
def test_second_redaction_counts_zero():
    log = AuditLog()
    log.append("admin", "alice", "read", "/doc", timestamp=1)
    first = log.redact_subject("alice", reason="r1", actor="dpo", timestamp=2)
    second = log.redact_subject("alice", reason="r2", actor="dpo", timestamp=3)
    assert first.count == 1
    assert second.count == 0
    assert second.erasure_entry.metadata == {"reason": "r2", "count": 0}
    assert len(log) == 3
    assert log.verify() == []


# README.md: "from_jsonl(text, genesis_hash=...) restores every field verbatim (redacted, pii_hash, entry_hash, prev_hash, etc.) without recomputing hashes, so tampered exports fail verify()."
def test_from_jsonl_preserves_redacted_and_detects_tampering():
    log = AuditLog()
    log.append("admin", "alice", "read", "/a", {"x": 1}, timestamp=1)
    log.append("admin", "bob", "read", "/b", {"x": 2}, timestamp=2)
    log.redact_subject("alice", reason="gdpr", actor="dpo", timestamp=3)
    exported = log.export_jsonl()

    reloaded = AuditLog.from_jsonl(exported)
    assert reloaded.entries[0].redacted is True
    assert reloaded.verify() == []

    rows = [json.loads(line) for line in exported.splitlines()]
    rows[1]["metadata"] = {"x": 999}
    tampered = "\n".join(json.dumps(r) for r in rows)
    bad_log = AuditLog.from_jsonl(tampered)
    errors = bad_log.verify()
    assert len(errors) == 1
    assert errors[0].seq == 2
    assert "pii_hash" in errors[0].reason


# README.md: "verify() checks every entry in order and returns all ChainError instances sorted by seq (never stopping at first error)."
def test_verify_reports_all_errors_without_stopping_at_first():
    log = AuditLog()
    log.append("admin", "alice", "read", "/a", {"x": 1}, timestamp=1)
    log.append("admin", "bob", "read", "/b", {"x": 2}, timestamp=2)
    log.append("admin", "carol", "read", "/c", {"x": 3}, timestamp=3)
    rows = [json.loads(line) for line in log.export_jsonl().splitlines()]
    rows[0]["resource"] = "/tampered"
    rows[1]["metadata"] = {"x": 999}
    rows[2]["prev_hash"] = "f" * 64
    tampered = "\n".join(json.dumps(r) for r in rows)
    errors = AuditLog.from_jsonl(tampered).verify()
    seqs = [err.seq for err in errors]
    assert 1 in seqs and 2 in seqs and 3 in seqs
    assert seqs == sorted(seqs)
    assert any(err.seq == 1 and "entry_hash" in err.reason for err in errors)
    assert any(err.seq == 2 and "pii_hash" in err.reason for err in errors)
    assert any(err.seq == 3 and "prev_hash" in err.reason for err in errors)


# README.md: "If entry.redacted: metadata != {} -> error with \"metadata\" in reason. Neither actor nor subject equals \"[REDACTED]\" -> error with \"redacted\" in reason."
def test_verify_rejects_improperly_redacted_and_fake_redacted_entries():
    log = AuditLog()
    log.append("admin", "alice", "read", "/a", {"email": "a@b"}, timestamp=1)
    log.append("admin", "bob", "read", "/b", {"email": "b@c"}, timestamp=2)
    log.redact_subject("alice", reason="gdpr", actor="dpo", timestamp=3)
    rows = [json.loads(line) for line in log.export_jsonl().splitlines()]
    # Redacted entry still holding metadata
    rows[0]["metadata"] = {"email": "leaked@b"}
    # Non-redacted non-erasure entry carrying [REDACTED]
    rows[1]["actor"] = REDACTED
    errors = AuditLog.from_jsonl("\n".join(json.dumps(r) for r in rows)).verify()
    assert any(err.seq == 1 and "metadata" in err.reason for err in errors)
    assert any(err.seq == 2 and "redacted" in err.reason for err in errors)


# README.md: "Empty/whitespace-only input returns an empty AuditLog. Invalid JSON or missing required fields raise AuditError."
def test_from_jsonl_edge_cases():
    empty = AuditLog.from_jsonl("   \n\t\n")
    assert len(empty) == 0
    assert empty.verify() == []
    with pytest.raises(AuditError):
        AuditLog.from_jsonl("{not json")
    with pytest.raises(AuditError):
        AuditLog.from_jsonl(json.dumps({"seq": 1}))
