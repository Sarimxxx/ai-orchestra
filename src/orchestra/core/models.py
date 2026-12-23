"""Validated, immutable domain records shared by the state store, providers and router."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

_PROVIDER_NAME = re.compile(r"^[a-z][a-z0-9-]{0,31}$")


def _provider_name(value: str) -> str:
    """Provider names come from the registry (``providers/registry.py``); stored rows
    may name a provider that is no longer installed, so only the form is checked."""
    if not _PROVIDER_NAME.fullmatch(value):
        raise ValueError(f"invalid provider name {value!r}")
    return value


ProviderName = Annotated[str, AfterValidator(_provider_name)]
WindowKind = Literal["5h", "weekly", "other"]
Outcome = Literal[
    "success", "failed", "quota", "auth", "timeout", "invalid-output", "denied", "policy"
]

#: What backs a finished run's result (ADR 0015). ``tests-changed``: the tests pass, but only
#: as the run changed them.
Proof = Literal["tests+review", "tests", "review", "tests-changed", "none"]


class Record(BaseModel):
    """Base for every record: unknown fields are errors, instances are immutable."""

    model_config = ConfigDict(extra="forbid", frozen=True)


def utc_now() -> datetime:
    return datetime.now(UTC)


class QuotaWindow(Record):
    """One rate-limit window. ``used_fraction=None`` means *unknown*, never 0%."""

    kind: WindowKind
    used_fraction: float | None = Field(default=None, ge=0.0, le=1.0)
    resets_at: datetime | None = None

    @property
    def remaining_fraction(self) -> float | None:
        return None if self.used_fraction is None else 1.0 - self.used_fraction


#: How long a quota that was read counts as the present one.
FRESH_FOR = timedelta(minutes=15)


class QuotaSnapshot(Record):
    """Quota of one pool (e.g. Antigravity "Gemini Models") at one moment."""

    provider: ProviderName
    pool: str = Field(min_length=1)
    windows: tuple[QuotaWindow, ...]
    observed_at: datetime = Field(default_factory=utc_now)
    source: str = Field(min_length=1)
    paid: tuple[str, ...] = Field(default=(), exclude=True)

    def current(self, now: datetime) -> bool:
        """A clock behind the observation cannot establish freshness."""
        return timedelta(0) <= now - self.observed_at <= FRESH_FOR and (
            self.source != "usage_file"
            or all(w.resets_at is not None and w.resets_at > now for w in self.windows)
        )

    @field_validator("observed_at")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("observed_at must be timezone-aware")
        return value


class AttemptRecord(Record):
    """One call to one provider CLI, successful or not."""

    run_id: int = Field(ge=1)
    provider: ProviderName
    model: str | None = None
    effort: str | None = None
    role: str = Field(min_length=1)
    outcome: Outcome
    duration_s: float = Field(ge=0.0)
    error: str | None = None
    started_at: datetime = Field(default_factory=utc_now)
