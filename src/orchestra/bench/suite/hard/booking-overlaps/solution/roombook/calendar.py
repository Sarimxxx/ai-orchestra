"""In-memory booking calendar service."""

from __future__ import annotations

from datetime import date, datetime

from roombook.errors import BookingError, ConflictError
from roombook.models import Occurrence, RecurrenceRule, SeriesBooking, SingleBooking
from roombook.recurrence import expand_series, generate_dates
from roombook.tz import intervals_overlap, to_utc, validate_interval


class BookingCalendar:
    """Manages single bookings, recurring series, overrides, and free slots."""

    def __init__(self) -> None:
        self._seq = 0
        self._singles: dict[str, SingleBooking] = {}
        self._series: dict[str, SeriesBooking] = {}

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq}"

    def _all_occurrences(self, room: str) -> list[Occurrence]:
        occs: list[Occurrence] = []
        for single in self._singles.values():
            if single.room == room:
                occs.append(
                    Occurrence(
                        booking_id=single.booking_id,
                        room=single.room,
                        start=single.start,
                        end=single.end,
                        title=single.title,
                    )
                )
        for series in self._series.values():
            if series.room == room:
                occs.extend(expand_series(series))
        return occs

    def _check_conflict(
        self,
        room: str,
        start: datetime,
        end: datetime,
        *,
        ignore_booking_id: str | None = None,
    ) -> None:
        for existing in self._all_occurrences(room):
            if ignore_booking_id is not None and existing.booking_id == ignore_booking_id:
                continue
            if intervals_overlap(start, end, existing.start, existing.end):
                raise ConflictError(
                    f"room {room!r} conflicts with {existing.booking_id}"
                )

    def book_single(self, room: str, start: datetime, end: datetime, title: str = "") -> str:
        validate_interval(start, end)
        self._check_conflict(room, start, end)
        booking_id = self._next_id("single")
        self._singles[booking_id] = SingleBooking(booking_id, room, start, end, title)
        return booking_id

    def book_series(
        self, room: str, start: datetime, end: datetime, rule: RecurrenceRule, title: str = ""
    ) -> str:
        s_utc, e_utc = validate_interval(start, end)
        series_id = self._next_id("series")
        series = SeriesBooking(series_id, room, start, end, e_utc - s_utc, rule, title)
        for occ in expand_series(series):
            self._check_conflict(room, occ.start, occ.end)
        self._series[series_id] = series
        return series_id

    def _get_series_and_validate_date(self, series_id: str, local_date: date) -> SeriesBooking:
        series = self._series.get(series_id)
        if series is None:
            raise BookingError(f"unknown series_id: {series_id!r}")
        if series.rule.until is None and series.rule.count is None:
            return series
        if local_date not in generate_dates(series.start.date(), series.rule):
            raise BookingError(f"date {local_date} is not part of series {series_id!r}")
        return series

    def cancel_occurrence(self, series_id: str, local_date: date) -> None:
        series = self._get_series_and_validate_date(series_id, local_date)
        series.overrides.pop(local_date, None)
        series.cancelled.add(local_date)

    def override_occurrence(
        self, series_id: str, local_date: date, new_start: datetime, new_end: datetime
    ) -> None:
        series = self._get_series_and_validate_date(series_id, local_date)
        validate_interval(new_start, new_end)
        occ_id = f"{series.series_id}#{local_date.isoformat()}"
        self._check_conflict(series.room, new_start, new_end, ignore_booking_id=occ_id)
        series.cancelled.discard(local_date)
        series.overrides[local_date] = (new_start, new_end)

    def reschedule_single(self, booking_id: str, new_start: datetime, new_end: datetime) -> None:
        single = self._singles.get(booking_id)
        if single is None:
            raise BookingError(f"unknown booking_id: {booking_id!r}")
        validate_interval(new_start, new_end)
        self._check_conflict(single.room, new_start, new_end, ignore_booking_id=booking_id)
        single.start = new_start
        single.end = new_end

    def occurrences_in(self, room: str, start: datetime, end: datetime) -> list[Occurrence]:
        validate_interval(start, end)
        occs: list[Occurrence] = []
        for single in self._singles.values():
            if single.room == room and intervals_overlap(single.start, single.end, start, end):
                occs.append(
                    Occurrence(single.booking_id, single.room, single.start, single.end, single.title)
                )
        for series in self._series.values():
            if series.room == room:
                occs.extend(expand_series(series, start, end))
        occs.sort(key=lambda o: (to_utc(o.start), o.booking_id))
        return occs

    def free_slots(
        self, room: str, window_start: datetime, window_end: datetime
    ) -> list[tuple[datetime, datetime]]:
        w_s, w_e = validate_interval(window_start, window_end)
        target_tz = window_start.tzinfo
        busy = self.occurrences_in(room, window_start, window_end)
        if not busy:
            return [(window_start, window_end.astimezone(target_tz))]

        slots: list[tuple[datetime, datetime]] = []
        cursor = w_s
        for occ in busy:
            o_s = max(to_utc(occ.start), w_s)
            o_e = min(to_utc(occ.end), w_e)
            if o_s > cursor:
                slots.append((cursor.astimezone(target_tz), o_s.astimezone(target_tz)))
            if o_e > cursor:
                cursor = o_e
        if cursor < w_e:
            slots.append((cursor.astimezone(target_tz), w_e.astimezone(target_tz)))
        return slots
