"""Audit entry model and hash computation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from auditlog.crypto import hash_payload

REDACTED = "[REDACTED]"
GENESIS_HASH = "0" * 64


def compute_pii_hash(actor: str, subject: str, metadata: dict[str, Any]) -> str:
    """Hash of personal fields preserved across erasure."""
    return hash_payload({"actor": actor, "subject": subject, "metadata": metadata})


def compute_entry_hash(
    *,
    seq: int,
    timestamp: int,
    action: str,
    resource: str,
    prev_hash: str,
    pii_hash: str,
) -> str:
    """Hash of the entry envelope (README.md, Hashing Rules)."""
    return hash_payload(
        {
            "seq": seq,
            "timestamp": timestamp,
            "action": action,
            "resource": resource,
            "prev_hash": prev_hash,
            "pii_hash": pii_hash,
        }
    )


@dataclass
class Entry:
    seq: int
    timestamp: int
    actor: str
    subject: str
    action: str
    resource: str
    metadata: dict[str, Any] = field(default_factory=dict)
    redacted: bool = False
    prev_hash: str = GENESIS_HASH
    entry_hash: str = ""
    pii_hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "timestamp": self.timestamp,
            "actor": self.actor,
            "subject": self.subject,
            "action": self.action,
            "resource": self.resource,
            "metadata": self.metadata,
            "redacted": self.redacted,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
            "pii_hash": self.pii_hash,
        }

    def envelope_hash(self) -> str:
        return hash_payload(
            {
                "seq": self.seq,
                "timestamp": self.timestamp,
                "actor": self.actor,
                "subject": self.subject,
                "action": self.action,
                "resource": self.resource,
                "metadata": self.metadata,
                "prev_hash": self.prev_hash,
                "pii_hash": self.pii_hash,
            }
        )
