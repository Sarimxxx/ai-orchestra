"""Read-only questions to the agents with automatic routing: ask, council, review.

These are the simple forms a window button or an MCP tool needs; the CLI keeps its
own richer options (explicit providers, models, members). Each one checks for
nesting itself and records its run like the CLI does, so ``orchestra history`` and
the window show the same runs.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from orchestra import autoroute, guard, service
from orchestra.application.runs import refuse_nested
from orchestra.core.config import Settings, Strategy, Tier
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes.council import CouncilResult, run_council
from orchestra.modes.review import ReviewReport, git_diff, run_review


def _text(value: str, what: str) -> str:
    text = value.strip()
    if not text:
        raise OrchestraError(f"empty {what}")
    return text


async def ask(
    settings: Settings,
    prompt: str,
    cwd: Path,
    *,
    tier: Tier | None = None,
    strategy: Strategy | None = None,
) -> autoroute.AutoRun:
    """One read-only question to the best agent the quota allows (``orchestra ask``)."""
    text = _text(prompt, "prompt")
    refuse_nested("ask")
    providers = service.build_providers(settings)
    with service.open_store(settings) as store:
        return await autoroute.run_routed(
            settings,
            providers,
            store,
            prompt=text,
            cwd=cwd,
            role_name="worker",
            tier=tier,
            access="read-only",
            strategy=strategy,
        )


async def council(
    settings: Settings,
    question: str,
    cwd: Path,
    *,
    size: int = 3,
    strategy: Strategy | None = None,
) -> CouncilResult:
    """Agents of different vendors answer independently; one more sums them up."""
    text = _text(question, "question")
    refuse_nested("council")
    providers = service.build_providers(settings)
    with service.open_store(settings) as store:
        router = await autoroute.make_router(settings, providers, store, strategy)
        members, reserves = autoroute.pick_council(router, max(2, size))
        synthesizer = autoroute.pick_one(router, "synthesizer")
        return await service.council(
            providers,
            store,
            text,
            cwd,
            members=members,
            synthesizer=synthesizer,
            reserves=reserves,
        )


@dataclass(frozen=True, slots=True)
class ReviewOutcome:
    report: ReviewReport
    #: What was reviewed: ``HEAD`` (the uncommitted changes) or ``<base>...HEAD``.
    target: str


async def review(
    settings: Settings,
    cwd: Path,
    *,
    base: str | None = None,
    strategy: Strategy | None = None,
) -> ReviewOutcome:
    """A critic reviews the uncommitted changes, new files included, or ``base...HEAD``.

    Nobody can be asked here, so a new secret in the diff stops the review."""
    refuse_nested("review")
    diff = await git_diff(cwd, base=base)
    target = "HEAD" if base is None else f"{base}...HEAD"
    if not diff.strip():
        what = "no uncommitted changes" if base is None else f"git diff {target} is empty"
        raise OrchestraError(f"nothing to review: {what}")
    providers = service.build_providers(settings)
    with service.open_store(settings) as store:
        router = await autoroute.make_router(settings, providers, store, strategy)
        critics = [autoroute.pick_one(router, "critic")]
        report = await service.review(
            providers, store, diff, cwd, critics, spec=None, test_log=None, author_vendor=None
        )
    return ReviewOutcome(report, target)


def prepare_council(question: str) -> str:
    """Validate the question and refuse nested calls before starting a council run."""
    text = _text(question, "question")
    refuse_nested("council")
    return text


async def run_council_for(
    settings: Settings,
    store: StateStore,
    run_id: int,
    question: str,
    cwd: Path,
    *,
    size: int = 3,
    strategy: Strategy | None = None,
) -> CouncilResult:
    """Run a council recorded under an already-created ``run_id``."""
    text = prepare_council(question)
    providers = service.build_providers(settings)
    router = await autoroute.make_router(settings, providers, store, strategy)
    members, reserves = autoroute.pick_council(router, max(2, size))
    synthesizer = autoroute.pick_one(router, "synthesizer")
    return await run_council(
        providers,
        text,
        cwd,
        members=members,
        synthesizer=synthesizer,
        reserves=reserves,
        record=service.make_recorder(store, run_id),
    )


async def prepare_review(cwd: Path, *, base: str | None = None) -> tuple[str, str]:
    """Validate nesting, load the diff and block new secrets before starting a review run."""
    refuse_nested("review")
    diff = await git_diff(cwd, base=base)
    target = "HEAD" if base is None else f"{base}...HEAD"
    if not diff.strip():
        what = "no uncommitted changes" if base is None else f"git diff {target} is empty"
        raise OrchestraError(f"nothing to review: {what}")
    if secrets := await asyncio.to_thread(guard.diff_secrets, diff):
        raise OrchestraError(
            "not reviewed, nothing was sent: "
            + "; ".join(map(str, secrets))
            + ". Remove it, or add a file with local credentials to .gitignore"
        )
    return diff, target


async def run_review_for(
    settings: Settings,
    store: StateStore,
    run_id: int,
    *,
    diff: str,
    target: str,
    cwd: Path,
    strategy: Strategy | None = None,
) -> ReviewOutcome:
    """Run a review of ``diff`` recorded under an already-created ``run_id``."""
    refuse_nested("review")
    providers = service.build_providers(settings)
    router = await autoroute.make_router(settings, providers, store, strategy)
    critics = [autoroute.pick_one(router, "critic")]
    report = await run_review(
        providers,
        diff,
        cwd,
        critics,
        spec=None,
        test_log=None,
        author_vendor=None,
        record=service.make_recorder(store, run_id),
    )
    return ReviewOutcome(report, target)
