"""Built-in workflows. Modes are data (``ModeSpec``); users add their own in
``[modes.<name>]`` with the same step kinds."""

from __future__ import annotations

from collections.abc import Mapping

from orchestra.core.config import ModeSpec, Settings
from orchestra.core.errors import OrchestraError

BUILTIN_MODES: Mapping[str, ModeSpec] = {
    "auto": ModeSpec(
        steps=("plan", "implement", "verify", "review"),
        instructions="Implement the task completely, with tests for new behaviour.",
    ),
    "fix": ModeSpec(
        steps=("repro", "expect-fail", "implement", "verify", "review"),
        instructions="This is a bug fix: first prove the bug with a failing test, then fix it.",
    ),
    "refactor": ModeSpec(
        steps=("baseline", "plan", "implement", "verify", "review"),
        instructions="Refactor without changing behaviour; the existing tests must stay green.",
    ),
    "test": ModeSpec(
        steps=("tests", "verify", "review"),
        instructions="Add meaningful tests; do not change production code.",
    ),
    "docs": ModeSpec(
        steps=("docs", "verify", "review"),
        instructions="Write or update documentation only; do not change code behaviour.",
    ),
    "plan": ModeSpec(
        steps=("plan",), writes=False, instructions="Produce a plan only; change nothing."
    ),
    "research": ModeSpec(
        steps=("research",), writes=False, instructions="Answer from the code with file references."
    ),
}


def all_modes(settings: Settings) -> dict[str, ModeSpec]:
    return {**BUILTIN_MODES, **settings.modes}


def get_mode(settings: Settings, name: str) -> ModeSpec:
    modes = all_modes(settings)
    if name not in modes:
        raise OrchestraError(f"unknown mode {name!r}; available: {', '.join(sorted(modes))}")
    return modes[name]
