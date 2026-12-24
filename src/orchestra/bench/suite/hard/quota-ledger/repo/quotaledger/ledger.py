"""Multi-window quota ledger implementation."""

from __future__ import annotations

from collections.abc import Sequence

from quotaledger.clock import ManualClock
from quotaledger.errors import QuotaExceeded, ReservationError
from quotaledger.reservations import Reservation
from quotaledger.windows import WindowSpec, current_bucket_usage, period_start


class QuotaLedger:
    def __init__(self, clock: ManualClock, windows: Sequence[WindowSpec]) -> None:
        self.clock = clock
        self._windows: dict[str, WindowSpec] = {w.name: w for w in windows}
        self._window_order: list[WindowSpec] = list(windows)
        self._reservations: dict[str, Reservation] = {}
        self._idempotency: dict[tuple[str, str], str] = {}
        self._committed: dict[tuple[str, str, int], int] = {}
        self._next_id = 0

    def _window(self, name: str) -> WindowSpec:
        if name not in self._windows:
            raise KeyError(f"unknown window: {name!r}")
        return self._windows[name]

    def _reserved_amounts_in(self, tenant: str, spec: WindowSpec, period: int) -> list[int]:
        out: list[int] = []
        for res in self._reservations.values():
            if res.tenant == tenant and period_start(res.created_at, spec.duration) == period:
                if res.status == "reserved":
                    out.append(res.amount)
        return out

    def usage(self, tenant: str, window_name: str) -> int:
        spec = self._window(window_name)
        period = period_start(self.clock.now(), spec.duration)
        return self._committed.get((tenant, spec.name, period), 0)

    def remaining(self, tenant: str, window_name: str) -> int:
        spec = self._window(window_name)
        period = period_start(self.clock.now(), spec.duration)
        used = self._committed.get((tenant, spec.name, period), 0)
        held = current_bucket_usage(self._reserved_amounts_in(tenant, spec, period))
        return max(0, spec.limit - used - held)

    def get(self, reservation_id: str) -> Reservation:
        if reservation_id not in self._reservations:
            raise ReservationError(f"unknown reservation: {reservation_id!r}")
        return self._reservations[reservation_id]

    def reserve(
        self,
        tenant: str,
        amount: int,
        *,
        ttl: int = 60,
        idempotency_key: str | None = None,
    ) -> Reservation:
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise ReservationError("amount must be a positive integer")
        if isinstance(ttl, bool) or not isinstance(ttl, int) or ttl <= 0:
            raise ReservationError("ttl must be a positive integer")
        now = self.clock.now()
        self._next_id += 1
        res_id = f"res-{self._next_id}"

        if idempotency_key is not None:
            key = (tenant, idempotency_key)
            if key in self._idempotency:
                existing = self._reservations[self._idempotency[key]]
                if existing.amount != amount:
                    raise ReservationError("idempotency key reused with different amount")
                return existing
            self._idempotency[key] = res_id

        for spec in self._window_order:
            if self.remaining(tenant, spec.name) < amount:
                raise QuotaExceeded(spec.name)

        res = Reservation(
            id=res_id,
            tenant=tenant,
            amount=amount,
            created_at=now,
            expires_at=now + ttl,
            status="reserved",
            idempotency_key=idempotency_key,
        )
        self._reservations[res_id] = res
        return res

    def commit(self, reservation_id: str, actual: int) -> Reservation:
        res = self.get(reservation_id)
        if res.status != "reserved":
            raise ReservationError(f"reservation {reservation_id!r} is {res.status}")
        if isinstance(actual, bool) or not isinstance(actual, int) or actual < 0 or actual > res.amount:
            raise ReservationError("actual must be between 0 and reserved amount")
        now = self.clock.now()
        res.status = "committed"
        res.committed = actual
        for spec in self._window_order:
            period = period_start(now, spec.duration)
            key = (res.tenant, spec.name, period)
            self._committed[key] = self._committed.get(key, 0) + actual
        return res

    def release(self, reservation_id: str) -> Reservation:
        res = self.get(reservation_id)
        if res.status != "reserved":
            raise ReservationError(f"reservation {reservation_id!r} is {res.status}")
        res.status = "released"
        return res
