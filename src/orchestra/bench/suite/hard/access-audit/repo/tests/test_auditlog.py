from auditlog import AuditLog


def test_append_and_verify_clean_log():
    log = AuditLog()
    e1 = log.append("admin", "alice", "read", "/docs/1", {"ip": "10.0.0.1"}, timestamp=100)
    e2 = log.append("admin", "bob", "write", "/docs/2", {"ip": "10.0.0.2"}, timestamp=110)
    assert e1.seq == 1
    assert e2.seq == 2
    assert e2.prev_hash == e1.entry_hash
    assert log.verify() == []


def test_export_and_reload_valid_log():
    log = AuditLog()
    log.append("ops", "alice", "login", "/auth", {"ok": True}, timestamp=1)
    log.append("ops", "bob", "logout", "/auth", timestamp=2)
    reloaded = AuditLog.from_jsonl(log.export_jsonl())
    assert len(reloaded) == 2
    assert reloaded.verify() == []
