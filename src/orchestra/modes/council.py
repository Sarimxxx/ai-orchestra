"""Council: the same question to several agents, independently, then one synthesis.

Research (RE-MAD, Debate-or-Vote 2025) shows independent answers + a single synthesis
beat multi-round debate, which drifts toward conformity. So: zero debate rounds, answers
are anonymized ("Answer A/B/C") before synthesis, and the human sees every answer.
"""

from __future__ import annotations

import asyncio
import string
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from orchestra.core.errors import OrchestraError
from orchestra.core.models import ProviderName
from orchestra.modes.common import Recorder, checked, no_record, run_role
from orchestra.prompts import compose, data_block
from orchestra.providers import Provider, TaskRequest, TaskResult
from orchestra.roles import RoleSpec
from orchestra.schemas import Answer, Synthesis, strict_json_schema

MEMBER_INSTRUCTIONS = (
    "You are one of several independent experts answering the same question. Think it "
    "through on your own; you may read files in the current repository for context, but "
    "do not modify anything. Give a direct answer, your confidence, the key points behind "
    "it and the main risks or caveats."
)
SYNTHESIS_INSTRUCTIONS = (
    "Several experts answered the question below independently. Compare their answers: "
    "list where they agree, where they disagree (name the answers by letter), the risks "
    "they raise, and give a final recommendation. Judge by the quality of the reasoning, "
    "not by how many experts agree."
)


@dataclass(frozen=True, slots=True)
class MemberAnswer:
    label: str
    role: RoleSpec
    result: TaskResult
    answer: Answer | None


@dataclass(frozen=True, slots=True)
class CouncilResult:
    question: str
    members: tuple[MemberAnswer, ...]
    synthesizer: RoleSpec | None
    synthesis: Synthesis | None
    synthesis_error: str | None = None

    @property
    def answered(self) -> tuple[MemberAnswer, ...]:
        return tuple(member for member in self.members if member.answer is not None)


async def run_council(
    providers: Mapping[ProviderName, Provider],
    question: str,
    cwd: Path,
    *,
    members: Sequence[RoleSpec],
    synthesizer: RoleSpec | None,
    reserves: Sequence[RoleSpec] = (),
    record: Recorder = no_record,
) -> CouncilResult:
    """``reserves`` take the place of members that fail, in this order."""
    if len(members) < 2:
        raise OrchestraError("a council needs at least two members")
    if len(members) + len(reserves) > len(string.ascii_uppercase):
        raise OrchestraError("too many council members")
    schema = strict_json_schema(Answer)
    prompt = compose(MEMBER_INSTRUCTIONS, f"Question:\n{question}")

    async def ask(role: RoleSpec) -> TaskResult:
        request = TaskRequest(
            prompt=prompt, cwd=cwd, model=role.model, effort=role.effort, json_schema=schema
        )
        return await run_role(providers, "member", role, request, record)

    spare = iter(reserves)

    async def seat(role: RoleSpec) -> list[tuple[RoleSpec, Answer | None, TaskResult]]:
        """Everyone who was asked for one place in the council; the last one may answer."""
        asked = []
        while True:
            answer, result = checked(Answer, await ask(role))
            asked.append((role, answer, result))
            following = next(spare, None) if answer is None else None
            if following is None:
                return asked
            role = following

    seats = await asyncio.gather(*(seat(role) for role in members))
    answers = tuple(
        MemberAnswer(string.ascii_uppercase[index], role, result, answer)
        for index, (role, answer, result) in enumerate(item for asked in seats for item in asked)
    )
    council = CouncilResult(question, answers, synthesizer, None)
    if synthesizer is None:
        return council
    if len(council.answered) < 2:
        return CouncilResult(
            question,
            answers,
            synthesizer,
            None,
            "fewer than two members answered; nothing to synthesize",
        )
    return await _synthesize(providers, council, synthesizer, cwd, record)


async def _synthesize(
    providers: Mapping[ProviderName, Provider],
    council: CouncilResult,
    synthesizer: RoleSpec,
    cwd: Path,
    record: Recorder,
) -> CouncilResult:
    blocks = [
        data_block(f"ANSWER-{member.label}", member.answer.model_dump_json(indent=2))
        for member in council.answered
        if member.answer is not None
    ]
    prompt = compose(SYNTHESIS_INSTRUCTIONS, f"Question:\n{council.question}", *blocks)
    request = TaskRequest(
        prompt=prompt,
        cwd=cwd,
        model=synthesizer.model,
        effort=synthesizer.effort,
        json_schema=strict_json_schema(Synthesis),
    )
    result = await run_role(providers, "synthesizer", synthesizer, request, record)
    synthesis, result = checked(Synthesis, result)
    error = None if synthesis else (result.error_message or "synthesis did not match the schema")
    return CouncilResult(council.question, council.members, synthesizer, synthesis, error)
