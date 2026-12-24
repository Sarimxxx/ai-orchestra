# auditlog

An append-only access audit log with a SHA-256 hash chain and GDPR-style subject erasure.

## Public API

* `AuditError(ValueError)` — base error for invalid log operations.
* `ChainError(AuditError)` — one integrity violation, with attributes `seq: int` and `reason: str`.
* `Entry` — immutable-style record with `seq`, `timestamp`, `actor`, `subject`, `action`, `resource`, `metadata`, `redacted`, `prev_hash`, `entry_hash`, `pii_hash`.
* `RedactionResult` — dataclass with `count: int` and `erasure_entry: Entry`.
* `AuditLog(genesis_hash: str = "0" * 64)`:
  * `append(actor, subject, action, resource, metadata=None, timestamp=0) -> Entry`
  * `entries -> list[Entry]` (returns copies so external callers cannot mutate stored entries)
  * `redact_subject(subject, reason, actor, timestamp=0) -> RedactionResult`
  * `verify() -> list[ChainError]`
  * `export_jsonl() -> str`
  * `from_jsonl(text, genesis_hash="0" * 64) -> AuditLog`
  * `len(log)` is the number of entries.
* Constant `REDACTED = "[REDACTED]"`.
* Hash helpers: `canonical_hash(obj) -> str`, `compute_pii_hash(actor, subject, metadata) -> str`, `compute_entry_hash(*, seq, timestamp, action, resource, prev_hash, pii_hash) -> str`.

## Hashing Rules

1. Hashes use canonical JSON (`json.dumps(obj, sort_keys=True, separators=(",", ":"))`) encoded as UTF-8, hashed with SHA-256 hex digest.
2. Each entry stores two hashes computed at append time:
   * `pii_hash`: canonical SHA-256 of `{"actor": actor, "subject": subject, "metadata": metadata}`.
   * `entry_hash`: canonical SHA-256 of `{"seq": seq, "timestamp": timestamp, "action": action, "resource": resource, "prev_hash": prev_hash, "pii_hash": pii_hash}`.
3. `redacted` is NOT part of `entry_hash` so erasing personal data never breaks the chain.
4. `append` deep-copies `metadata` (default `{}`) so later mutation of the caller's dict or nested values cannot alter stored entries.

## Subject Erasure

`redact_subject(subject, reason, actor, timestamp=0)` must:

1. Validate **before** mutating anything: `subject`, `actor`, and `reason` must be non-empty strings after `.strip()`, and `subject` must not equal `"[REDACTED]"`. Otherwise raise `AuditError` leaving the log unchanged.
2. Find every **non-redacted** entry where `entry.subject == subject` **or** `entry.actor == subject`.
3. For each matching entry: set `metadata = {}`, replace `subject` with `"[REDACTED]"` if it equaled `subject`, replace `actor` with `"[REDACTED]"` if it equaled `subject`, set `redacted = True`, and preserve both `pii_hash` and `entry_hash`.
4. Append a new erasure audit entry (`redacted = False`) with:
   * `action = "erasure"`
   * `resource = f"subject:{canonical_hash({'subject': subject})[:16]}"` (never the raw subject)
   * `subject = "[REDACTED]"`
   * `actor = "[REDACTED]"` if `actor == subject` else `actor` (self-erasure must not reintroduce the erased identifier)
   * `metadata = {"reason": reason, "count": count}`
5. Calling `redact_subject` a second time for the same subject is safe: already-redacted entries are not touched again, so `count` is `0`, and a new erasure record is appended.

## Verification Rules

`verify()` checks **every** entry in order and returns **all** `ChainError` instances sorted by `seq` (never stopping at the first error). For each entry (expecting `expected_seq = 1, 2, ...` and `expected_prev = genesis_hash`, then prior `entry.entry_hash`):

1. `seq != expected_seq` -> error with `"seq"` in `reason`.
2. `prev_hash != expected_prev` -> error with `"prev_hash"` in `reason`.
3. `entry_hash` does not match the canonical envelope hash -> error with `"entry_hash"` in `reason`.
4. If `not entry.redacted`:
   * Recomputed `pii_hash` from live `(actor, subject, metadata)` does not match `entry.pii_hash` -> error with `"pii_hash"` in `reason`.
   * If `actor == "[REDACTED]"` or `subject == "[REDACTED]"` when `action != "erasure"` -> error with `"redacted"` in `reason`. (An erasure entry legitimately has `subject == "[REDACTED]"` and, for self-erasure, `actor == "[REDACTED]"`.)
5. If `entry.redacted`:
   * `metadata != {}` -> error with `"metadata"` in `reason`.
   * Neither `actor` nor `subject` equals `"[REDACTED]"` -> error with `"redacted"` in `reason`.

After checking an entry, `expected_prev` advances to that entry's stored `entry_hash`, and `expected_seq` advances to `expected_seq + 1` (so a single tampered entry does not falsely cascade `prev_hash` errors if its own `entry_hash` was kept intact).

## Serialization

`export_jsonl()` writes one JSON object per line with UTF-8 fields. `AuditLog.from_jsonl(text, genesis_hash=...)` restores every field verbatim (`redacted`, `pii_hash`, `entry_hash`, `prev_hash`, etc.) without recomputing hashes, so tampered exports fail `verify()`. Empty/whitespace-only input returns an empty `AuditLog`. Invalid JSON or missing required fields raise `AuditError`.
