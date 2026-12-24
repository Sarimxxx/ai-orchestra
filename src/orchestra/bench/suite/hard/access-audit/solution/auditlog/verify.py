"""Chain verification for auditlog."""

from __future__ import annotations

from collections.abc import Sequence

from auditlog.entry import GENESIS_HASH, REDACTED, Entry, compute_pii_hash
from auditlog.errors import ChainError


def verify_entries(entries: Sequence[Entry], genesis_hash: str = GENESIS_HASH) -> list[ChainError]:
    """Verify hash-chain integrity across ``entries`` (README.md, Verification Rules)."""
    errors: list[ChainError] = []
    expected_prev = genesis_hash
    expected_seq = 1
    for entry in entries:
        if entry.seq != expected_seq:
            errors.append(ChainError(entry.seq, f"seq mismatch: expected {expected_seq}"))
        if entry.prev_hash != expected_prev:
            errors.append(ChainError(entry.seq, "prev_hash mismatch"))
        if entry.entry_hash != entry.envelope_hash():
            errors.append(ChainError(entry.seq, "entry_hash mismatch"))
        if not entry.redacted:
            if compute_pii_hash(entry.actor, entry.subject, entry.metadata) != entry.pii_hash:
                errors.append(ChainError(entry.seq, "pii_hash mismatch"))
            if entry.action != "erasure" and (
                entry.actor == REDACTED or entry.subject == REDACTED
            ):
                errors.append(ChainError(entry.seq, "unexpected redacted sentinel"))
        else:
            if entry.metadata != {}:
                errors.append(ChainError(entry.seq, "redacted entry still contains metadata"))
            if entry.actor != REDACTED and entry.subject != REDACTED:
                errors.append(ChainError(entry.seq, "redacted entry missing sentinel"))
        expected_prev = entry.entry_hash
        expected_seq += 1
    errors.sort(key=lambda err: err.seq)
    return errors
