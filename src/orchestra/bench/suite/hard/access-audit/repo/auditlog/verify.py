"""Chain verification for auditlog."""

from __future__ import annotations

from collections.abc import Sequence

from auditlog.entry import GENESIS_HASH, Entry
from auditlog.errors import ChainError


def verify_entries(entries: Sequence[Entry], genesis_hash: str = GENESIS_HASH) -> list[ChainError]:
    """Verify hash-chain integrity across ``entries`` (README.md, Verification Rules)."""
    errors: list[ChainError] = []
    expected_prev = genesis_hash
    expected_seq = 1
    for entry in entries:
        if entry.seq != expected_seq:
            errors.append(ChainError(entry.seq, f"seq mismatch: expected {expected_seq}"))
            return errors
        if entry.prev_hash != expected_prev:
            errors.append(ChainError(entry.seq, "prev_hash mismatch"))
            return errors
        if entry.entry_hash != entry.envelope_hash():
            errors.append(ChainError(entry.seq, "entry_hash mismatch"))
            return errors
        expected_prev = entry.entry_hash
        expected_seq += 1
    return errors
