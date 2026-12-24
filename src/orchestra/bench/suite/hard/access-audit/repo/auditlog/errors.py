"""Error types for auditlog."""

from __future__ import annotations


class AuditError(ValueError):
    """Raised on invalid audit log operations or malformed serialized data."""


class ChainError(AuditError):
    """Describes a single integrity violation detected during verification."""

    def __init__(self, seq: int, reason: str) -> None:
        super().__init__(f"seq {seq}: {reason}")
        self.seq = seq
        self.reason = reason
