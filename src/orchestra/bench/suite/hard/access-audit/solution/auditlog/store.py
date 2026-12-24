"""In-memory append-only audit log with erasure and JSONL serialization."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any

from auditlog.crypto import canonical_hash
from auditlog.entry import GENESIS_HASH, REDACTED, Entry, compute_pii_hash
from auditlog.errors import AuditError, ChainError
from auditlog.verify import verify_entries


@dataclass(frozen=True)
class RedactionResult:
    count: int
    erasure_entry: Entry


_REQUIRED_FIELDS = (
    "seq",
    "timestamp",
    "actor",
    "subject",
    "action",
    "resource",
    "metadata",
    "redacted",
    "prev_hash",
    "entry_hash",
    "pii_hash",
)


class AuditLog:
    def __init__(self, genesis_hash: str = GENESIS_HASH) -> None:
        self.genesis_hash = genesis_hash
        self._entries: list[Entry] = []

    @property
    def entries(self) -> list[Entry]:
        return [copy.deepcopy(e) for e in self._entries]

    def __len__(self) -> int:
        return len(self._entries)

    def append(
        self,
        actor: str,
        subject: str,
        action: str,
        resource: str,
        metadata: dict[str, Any] | None = None,
        timestamp: int = 0,
    ) -> Entry:
        seq = len(self._entries) + 1
        prev_hash = self._entries[-1].entry_hash if self._entries else self.genesis_hash
        meta = copy.deepcopy(metadata) if metadata is not None else {}
        pii_hash = compute_pii_hash(actor, subject, meta)
        entry = Entry(
            seq=seq,
            timestamp=timestamp,
            actor=actor,
            subject=subject,
            action=action,
            resource=resource,
            metadata=meta,
            redacted=False,
            prev_hash=prev_hash,
            pii_hash=pii_hash,
        )
        entry.entry_hash = entry.envelope_hash()
        self._entries.append(entry)
        return copy.deepcopy(entry)

    def redact_subject(
        self,
        subject: str,
        reason: str,
        actor: str,
        timestamp: int = 0,
    ) -> RedactionResult:
        if not isinstance(subject, str) or not subject.strip():
            raise AuditError("subject must be non-empty")
        if subject == REDACTED:
            raise AuditError("cannot redact the redaction sentinel")
        if not isinstance(reason, str) or not reason.strip():
            raise AuditError("reason must be non-empty")
        if not isinstance(actor, str) or not actor.strip():
            raise AuditError("actor must be non-empty")

        count = 0
        for entry in self._entries:
            if not entry.redacted and (entry.subject == subject or entry.actor == subject):
                if entry.subject == subject:
                    entry.subject = REDACTED
                if entry.actor == subject:
                    entry.actor = REDACTED
                entry.metadata = {}
                entry.redacted = True
                count += 1

        subject_tag = canonical_hash({"subject": subject})[:16]
        erasure_actor = REDACTED if actor == subject else actor
        erasure_entry = self.append(
            actor=erasure_actor,
            subject=REDACTED,
            action="erasure",
            resource=f"subject:{subject_tag}",
            metadata={"reason": reason, "count": count},
            timestamp=timestamp,
        )
        return RedactionResult(count=count, erasure_entry=erasure_entry)

    def verify(self) -> list[ChainError]:
        return verify_entries(self._entries, genesis_hash=self.genesis_hash)

    def export_jsonl(self) -> str:
        return "\n".join(json.dumps(entry.to_dict(), sort_keys=True) for entry in self._entries)

    @classmethod
    def from_jsonl(cls, text: str, genesis_hash: str = GENESIS_HASH) -> AuditLog:
        log = cls(genesis_hash=genesis_hash)
        stripped = text.strip()
        if not stripped:
            return log
        for line_no, line in enumerate(stripped.splitlines(), 1):
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise AuditError(f"invalid JSON on line {line_no}: {exc}") from exc
            if not isinstance(raw, dict):
                raise AuditError(f"line {line_no} is not a JSON object")
            missing = [key for key in _REQUIRED_FIELDS if key not in raw]
            if missing:
                raise AuditError(f"line {line_no} missing fields: {', '.join(missing)}")
            entry = Entry(
                seq=raw["seq"],
                timestamp=raw["timestamp"],
                actor=raw["actor"],
                subject=raw["subject"],
                action=raw["action"],
                resource=raw["resource"],
                metadata=copy.deepcopy(raw["metadata"]),
                redacted=bool(raw["redacted"]),
                prev_hash=raw["prev_hash"],
                entry_hash=raw["entry_hash"],
                pii_hash=raw["pii_hash"],
            )
            log._entries.append(entry)
        return log
