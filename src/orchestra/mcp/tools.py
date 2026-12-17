"""The MCP tools as plain async functions: arguments in, JSON-ready dicts out.

Each one resolves the folder, loads that project's settings and calls the same
application layer as the CLI and the window. Errors are :class:`OrchestraError`; the
server turns them into tool errors the calling model can read. Agent text is cleaned
by :mod:`orchestra.gui.views` (no escapes or control characters).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from orchestra import autoroute, roles, service
from orchestra.application import queries
from orchestra.application import status as app_status
from orchestra.application.projects import Project
from orchestra.application.runs import refuse_inside_run
from orchestra.core.config import Settings, Strategy, Tier
from orchestra.core.errors import OrchestraError
from orchestra.gui import views

Json = dict[str, Any]
RouteRole = Literal["planner", "worker", "critic", "scout", "synthesizer", "member"]

#: The largest council a tool call may ask for (each member is one agent call).
MAX_COUNCIL = 5


class Workspace:
    """Where the server was started and with which profile: the default folder."""

    def __init__(self, root: Path, profile: str | None = None) -> None:
        self.root = root.resolve()
        self.profile = profile

    def project(self, cwd: str | None) -> Project:
        """The folder a tool works in: ``cwd`` (absolute, or relative to the server's
        folder) or the server's folder. It must exist and be a folder."""
        folder = self.root if not cwd or not cwd.strip() else (self.root / cwd.strip())
        folder = folder.resolve()
        if not folder.is_dir():
            raise OrchestraError(f"not a folder: {folder}")
        return Project.at(folder, profile=self.profile)

    def settings(self, project: Project, strategy: Strategy | None) -> Settings:
        overrides = {"routing": {"strategy": strategy}} if strategy else None
        return project.settings(overrides)


def _agents_allowed(settings: Settings, command: str) -> Settings:
    """Refuse before any agent starts when an agent ai-orchestra launched is calling."""
    with service.open_store(settings) as store:
        refuse_inside_run(store, command)
    return settings


def _drop_type(payload: Json) -> Json:
    payload.pop("type", None)
    return payload


async def ask(
    space: Workspace,
    prompt: str,
    *,
    cwd: str | None = None,
    tier: Tier | None = None,
    strategy: Strategy | None = None,
) -> Json:
    project = space.project(cwd)
    found = await queries.ask(
        _agents_allowed(space.settings(project, strategy), "ask"),
        prompt,
        project.root,
        tier=tier,
        strategy=strategy,
    )
    payload = _drop_type(views.answer(found))
    if not found.result.ok:
        raise OrchestraError(payload["error"] or "no agent answered")
    return payload


async def council(
    space: Workspace,
    question: str,
    *,
    cwd: str | None = None,
    size: int = 3,
    strategy: Strategy | None = None,
) -> Json:
    if not 2 <= size <= MAX_COUNCIL:
        raise OrchestraError(f"size must be between 2 and {MAX_COUNCIL}")
    project = space.project(cwd)
    result = await queries.council(
        _agents_allowed(space.settings(project, strategy), "council"),
        question,
        project.root,
        size=size,
        strategy=strategy,
    )
    payload = _drop_type(views.council(result))
    if not payload["ok"]:
        raise OrchestraError("no council member answered")
    return payload


async def review(
    space: Workspace,
    *,
    cwd: str | None = None,
    base: str | None = None,
    strategy: Strategy | None = None,
) -> Json:
    project = space.project(cwd)
    outcome = await queries.review(
        _agents_allowed(space.settings(project, strategy), "review"),
        project.root,
        base=base or None,
        strategy=strategy,
    )
    payload = _drop_type(views.review(outcome))
    if not payload["ok"]:
        raise OrchestraError("no critic returned a review")
    return payload


async def status(space: Workspace, *, cwd: str | None = None) -> Json:
    project = space.project(cwd)
    rows = await app_status.pools(space.settings(project, None))
    return {"pools": [views.pool(row) for row in rows]}


async def route(
    space: Workspace,
    *,
    role: RouteRole = "worker",
    tier: Tier | None = None,
    author: str | None = None,
    cwd: str | None = None,
    strategy: Strategy | None = None,
) -> Json:
    project = space.project(cwd)
    settings = space.settings(project, strategy)
    exclude = {roles.parse_role(author).vendor} if author else set()
    providers = service.build_providers(settings)
    with service.open_store(settings) as store:
        router = await autoroute.make_router(settings, providers, store, strategy)
        decision = router.decide(role, tier, exclude_vendors=exclude)
    return {
        "role": decision.role_name,
        "tier": decision.tier,
        "strategy": decision.strategy,
        "explicit": decision.explicit,
        "chosen": str(decision.chosen.role) if decision.chosen else None,
        "ranked": [
            {
                "role": str(item.role),
                "pool": item.pool,
                "state": item.state,
                "score": round(item.score, 3),
                "reasons": [views.text(reason) for reason in item.reasons],
            }
            for item in decision.ranked
        ],
        "excluded": [
            {"role": str(spec), "reason": views.text(why)} for spec, why in decision.excluded
        ],
    }
