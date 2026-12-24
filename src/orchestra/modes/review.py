"""Review: a blind critic from a different vendor reads the spec, the diff and the test log.

Following SWE-Review / FALCON, the critic gets repository access (read-only) plus the
execution evidence, but never the author's reasoning — and never the author's vendor.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from orchestra.core.errors import DiffTooLargeError, OrchestraError
from orchestra.core.models import ProviderName
from orchestra.diffs import condense
from orchestra.modes.common import Recorder, checked, no_record, run_role
from orchestra.prompts import compose, data_block
from orchestra.providers import Provider, TaskRequest, TaskResult
from orchestra.roles import RoleSpec, ensure_independent_critic
from orchestra.schemas import SEVERITY_RANK, Finding, Review, strict_json_schema
from orchestra.workspace import uncommitted_diff, user_diff

MAX_DIFF_CHARS = 400_000
_GIT_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/~^-]{0,199}$")
_SAME_SPOT_LINES = 3

CRITIC_INSTRUCTIONS = """\
You are a senior code reviewer. Review ONLY the change shown in the diff. You may read \
files in the repository for context; do not modify anything.
Report real defects: bugs, regressions, security problems, data loss, race conditions, \
broken edge cases, missing tests for risky logic. Ignore style nits and personal taste.
Severity: critical = data loss / security hole / crash on main path; high = wrong result \
in a realistic case; medium = edge case or maintainability risk; low = minor; info = note.
Use file paths relative to the repository and line numbers of the new version (0 if \
unknown). If the change is correct, return verdict "approve" with no findings."""


@dataclass(frozen=True, slots=True)
class CriticOutcome:
    critic: RoleSpec
    result: TaskResult
    review: Review | None


@dataclass(frozen=True, slots=True)
class MergedFinding:
    finding: Finding
    critics: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReviewReport:
    outcomes: tuple[CriticOutcome, ...]
    findings: tuple[MergedFinding, ...]
    #: Long lock files: the critics saw only their numbers (:func:`orchestra.diffs.condense`).
    unseen: tuple[str, ...] = ()

    def worst_rank(self) -> int | None:
        ranks = [SEVERITY_RANK[item.finding.severity] for item in self.findings]
        return min(ranks) if ranks else None

    def blocks_at(self, fail_on: str) -> bool:
        worst = self.worst_rank()
        return worst is not None and worst <= SEVERITY_RANK[fail_on]


async def git_diff(cwd: Path, *, base: str | None = None, staged: bool = False) -> str:
    """What to review: the uncommitted changes with new files, only the ``staged`` ones, or
    the commits since ``base``."""
    if staged:
        return await user_diff(cwd, "--cached")
    if base is None:
        return await uncommitted_diff(cwd)
    if not _GIT_REF.fullmatch(base):
        raise OrchestraError(f"invalid git ref {base!r}")
    return await user_diff(cwd, f"{base}...HEAD")


def build_prompt(
    diff: str, spec: str | None, test_log: str | None, concern: str | None = None
) -> str:
    """``concern`` is a question of the engine to the critic, before the data."""
    blocks = [concern] if concern else []
    if spec:
        blocks.append(data_block("SPEC", spec))
    blocks.append(data_block("DIFF", diff))
    if test_log:
        blocks.append(data_block("TEST-LOG", test_log))
    return compose(CRITIC_INSTRUCTIONS, *blocks)


async def run_review(
    providers: Mapping[ProviderName, Provider],
    diff: str,
    cwd: Path,
    critics: Sequence[RoleSpec],
    *,
    spec: str | None = None,
    test_log: str | None = None,
    concern: str | None = None,
    author_vendor: str | None = None,
    record: Recorder = no_record,
) -> ReviewReport:
    if not diff.strip():
        raise OrchestraError("the diff is empty; nothing to review")
    diff, unseen = condense(diff)
    if len(diff) > MAX_DIFF_CHARS:
        raise DiffTooLargeError(
            f"the diff has {len(diff):,} characters (limit {MAX_DIFF_CHARS:,}); "
            "review a narrower range instead of truncating it"
        )
    if not critics:
        raise OrchestraError("at least one critic is required")
    for critic in critics:
        ensure_independent_critic(critic, author_vendor)
    prompt = build_prompt(diff, spec, test_log, concern)
    schema = strict_json_schema(Review)

    async def one(critic: RoleSpec) -> CriticOutcome:
        request = TaskRequest(
            prompt=prompt, cwd=cwd, model=critic.model, effort=critic.effort, json_schema=schema
        )
        result = await run_role(providers, "critic", critic, request, record)
        review, result = checked(Review, result)
        return CriticOutcome(critic, result, review)

    outcomes = tuple(await asyncio.gather(*(one(critic) for critic in critics)))
    return ReviewReport(outcomes, merge_findings(outcomes), tuple(unseen))


def merge_findings(outcomes: Sequence[CriticOutcome]) -> tuple[MergedFinding, ...]:
    """Group findings that point at the same spot; agreement is shown, not voted on."""
    merged: list[MergedFinding] = []
    for outcome in outcomes:
        if outcome.review is None:
            continue
        name = str(outcome.critic)
        for finding in outcome.review.findings:
            for index, existing in enumerate(merged):
                if _same_spot(existing.finding, finding) and name not in existing.critics:
                    worse = min(
                        (existing.finding, finding), key=lambda f: SEVERITY_RANK[f.severity]
                    )
                    merged[index] = MergedFinding(worse, (*existing.critics, name))
                    break
            else:
                merged.append(MergedFinding(finding, (name,)))
    merged.sort(
        key=lambda item: (
            SEVERITY_RANK[item.finding.severity],
            item.finding.file,
            item.finding.line,
        )
    )
    return tuple(merged)


def _same_spot(left: Finding, right: Finding) -> bool:
    if not left.file or left.file != right.file:
        return False
    if left.line == 0 or right.line == 0:
        return left.title.strip().lower() == right.title.strip().lower()
    return abs(left.line - right.line) <= _SAME_SPOT_LINES
