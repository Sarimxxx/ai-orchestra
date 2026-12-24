"""Reservation record and state tracking."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Reservation:
    """Capacity hold tracked by :class:`quotaledger.QuotaLedger`."""

    id: str
    tenant: str
    amount: int
    created_at: int
    expires_at: int
    status: str = "reserved"
    committed: int = 0
    idempotency_key: str | None = None

    def is_expired(self, now: int) -> bool:
        """Return ``True`` when an active reservation has reached ``expires_at``."""
        return self.status == "reserved" and now >= self.expires_at

    def refresh_status(self, now: int) -> str:
        """Transition a ``"reserved"`` hold to ``"expired"`` once ``now >= expires_at``."""
        if self.is_expired(now):
            self.status = "expired"
        return self.status

    def is_final(self) -> bool:
        """Return ``True`` when no further transitions are allowed."""
        return self.status in ("committed", "released", "expired")

    def unused_amount(self) -> int:
        """Return quota returned after a commit, or full amount if released/expired."""
        if self.status == "committed":
            return max(0, self.amount - self.committed)
        if self.status in ("released", "expired"):
            return self.amount
        return 0

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly snapshot dictionary for diagnostics."""
        return {
            "id": self.id,
            "tenant": self.tenant,
            "amount": self.amount,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "status": self.status,
            "committed": self.committed,
            "idempotency_key": self.idempotency_key,
        }
