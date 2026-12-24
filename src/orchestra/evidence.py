"""What a run found out about its result, kept for ``orchestra report`` (ADR 0015).

The checks, the review and the notes live in the process that ran them. :func:`save` writes
the short form into the run's record when the run ends, so that a passport can be made later.
Names and verdicts only: the output of the tests stays out, it may hold paths and secrets.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, ValidationError

from orchestra import guard
from orchestra.checks import Check
from orchestra.core.state import StateStore
from orchestra.modes.review import ReviewReport
from orchestra.schemas import Finding
from orchestra.workspace import VerifyResult

META_KEY = "evidence"
#: The most items kept of one kind, and the most characters of one text.
_MOST, _LONGEST = 50, 4000
UNKNOWN = "(a command that was not recorded)"


class _Part(BaseModel):
    # a newer version may have written more
    model_config = ConfigDict(frozen=True, extra="ignore")


class Checked(_Part):
    """One round of the checks."""

    commands: tuple[str, ...] = ()
    #: ``passed``, ``failed`` or ``no-tests`` (:attr:`VerifyResult.outcome`).
    outcome: str = ""
    failed: tuple[str, ...] = ()
    failures: tuple[str, ...] = ()
    #: How many failures there were; :attr:`failures` may have fewer.
    failure_count: int = 0
    flaky: tuple[str, ...] = ()

    @classmethod
    def of(cls, result: VerifyResult, checks: Sequence[Check]) -> Checked:
        """``checks`` are the commands with their arguments apart. One that is missing there
        is not named: it could hold a password."""
        public = {check.name: check.public_name for check in checks}
        return cls(
            commands=tuple(public.get(name, UNKNOWN) for name in result.commands),
            outcome=result.outcome,
            failed=tuple(public.get(name, UNKNOWN) for name in result.failed),
            failures=tuple(failure.test for failure in result.failures[:_MOST]),
            failure_count=len(result.failures),
            flaky=result.flaky[:_MOST],
        )


class Critic(_Part):
    role: str
    verdict: str | None = None
    summary: str = ""


class Evidence(_Part):
    before: Checked | None = None
    after: Checked | None = None
    #: The original tests with the new code, if the change edited tests or their settings.
    original: Checked | None = None
    changed_tests: tuple[str, ...] = ()
    #: Files outside git without which the checks do not pass.
    leans_on: tuple[str, ...] = ()
    #: The checks fail, but only as they did before the run.
    failed_before: bool = False
    critics: tuple[Critic, ...] = ()
    #: The critics saw the last version of the code, not an earlier one.
    review_is_current: bool = False
    findings: tuple[Finding, ...] = ()
    #: The critic saw only the numbers of these files.
    unseen: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    #: What still waits for a person's yes.
    risks: tuple[str, ...] = ()


def of_review(review: ReviewReport | None) -> tuple[tuple[Critic, ...], tuple[Finding, ...]]:
    if review is None:
        return (), ()
    critics = tuple(
        Critic(role=str(one.critic), verdict=one.review.verdict, summary=one.review.summary)
        if one.review
        else Critic(role=str(one.critic))
        for one in review.outcomes
    )
    return critics, tuple(item.finding for item in review.findings[:_MOST])


def texts(items: Sequence[str], checks: Sequence[Check]) -> tuple[str, ...]:
    """Notes for a person, with the commands of ``checks`` as they may leave this machine."""
    names = {
        form(check.name): form(check.public_name)
        for check in checks
        for form in (str, guard.visible)  # notes name them in both ways
        if check.name != check.public_name
    }
    kept = []
    for item in items[:_MOST]:
        text = item
        for name in sorted(names, key=len, reverse=True):
            text = text.replace(name, names[name])
        kept.append(text[:_LONGEST])
    return tuple(kept)


def save(store: StateStore, run_id: int, evidence: Evidence) -> None:
    store.set_meta(run_id, META_KEY, evidence.model_dump_json(exclude_defaults=True))


def load(meta: dict[str, str]) -> Evidence | None:
    """``None`` for a run from before this was kept, or a record that cannot be read."""
    try:
        return Evidence.model_validate_json(meta[META_KEY])
    except (KeyError, ValidationError):
        return None
