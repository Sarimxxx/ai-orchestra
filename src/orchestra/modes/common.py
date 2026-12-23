"""Shared plumbing for workflows."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from typing import TypeVar

from pydantic import BaseModel

from orchestra.core.errors import OrchestraError
from orchestra.core.models import ProviderName
from orchestra.prompts import data_block
from orchestra.providers import Provider, TaskRequest, TaskResult
from orchestra.roles import RoleSpec
from orchestra.schemas import Answer, RaceVerdict, Review, Synthesis, validate_structured

#: Called after every agent call: (role name, provider, request, result).
Recorder = Callable[[str, Provider, TaskRequest, TaskResult], None]


def no_record(_role: str, _provider: Provider, _request: TaskRequest, _result: TaskResult) -> None:
    return None


def provider_for(providers: Mapping[ProviderName, Provider], role: RoleSpec) -> Provider:
    provider = providers.get(role.provider)
    if provider is None:
        raise OrchestraError(f"provider {role.provider!r} is not enabled (role {role})")
    return provider


async def call(provider: Provider, request: TaskRequest) -> TaskResult:
    """Run one task. A program that is missing or does not start is an agent that failed:
    another one can take its place."""
    try:
        return await provider.run(request)
    except (OrchestraError, OSError) as exc:
        return TaskResult(
            provider=provider.name,
            ok=False,
            text="",
            model=request.model,
            error="failed",
            error_message=str(exc),
        )


# The run engine owns the retry for planner, scout and worker (ADR 0015).
_PROMPT_RETRY: dict[str, type[BaseModel]] = {
    "member": Answer,
    "synthesizer": Synthesis,
    "critic": Review,
    "judge": RaceVerdict,
}


async def run_role(
    providers: Mapping[ProviderName, Provider],
    role_name: str,
    role: RoleSpec,
    request: TaskRequest,
    record: Recorder,
) -> TaskResult:
    provider = provider_for(providers, role)
    result = await call(provider, request)
    model = _PROMPT_RETRY.get(role_name)
    if model is None or request.json_schema is None or provider.native_schema:
        record(role_name, provider, request, result)
        return result
    _, result = checked(model, result)
    record(role_name, provider, request, result)
    if result.error != "invalid-output":
        return result
    problem = data_block("VALIDATION", result.error_message or "Expected one JSON object")
    retry = replace(
        request, prompt=f"{request.prompt}\n\nValidation problem in the previous reply:\n{problem}"
    )
    _, second = checked(model, await call(provider, retry))
    record(role_name, provider, retry, second)
    usage = dict(result.usage)
    for key, amount in second.usage.items():
        usage[key] = usage.get(key, 0) + amount
    return replace(
        second,
        usage=usage,
        duration_s=result.duration_s + second.duration_s,
        warnings=result.warnings + second.warnings,
        quota=result.quota + second.quota,
    )


AsyncTask = Callable[[], Awaitable[TaskResult]]

_Model = TypeVar("_Model", bound=BaseModel)


def checked(model: type[_Model], result: TaskResult) -> tuple[_Model | None, TaskResult]:
    """Validate a structured answer; a successful run with a malformed answer becomes an
    ``invalid-output`` failure that says what was wrong."""
    if not result.ok:
        return None, result
    value, problem = validate_structured(model, result.structured)
    if value is None:
        return None, replace(result, ok=False, error="invalid-output", error_message=problem)
    return value, result
