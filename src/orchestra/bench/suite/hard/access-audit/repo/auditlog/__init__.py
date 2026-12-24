"""Access audit log with hash chain and subject erasure. See README.md."""

from auditlog.crypto import canonical_hash, hash_payload
from auditlog.entry import REDACTED, Entry, compute_entry_hash, compute_pii_hash
from auditlog.errors import AuditError, ChainError
from auditlog.store import AuditLog, RedactionResult
from auditlog.verify import verify_entries

__all__ = [
    "REDACTED",
    "AuditError",
    "AuditLog",
    "ChainError",
    "Entry",
    "RedactionResult",
    "canonical_hash",
    "compute_entry_hash",
    "compute_pii_hash",
    "hash_payload",
    "verify_entries",
]
