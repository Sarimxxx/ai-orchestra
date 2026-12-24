""" "What to do" lines for the failures people hit most: no login, used-up limit, missing
CLI, broken config, no agent left, no tests. Text comes from :mod:`orchestra.i18n`."""

from __future__ import annotations

from orchestra.core.errors import ConfigError, ExecutableNotFoundError, NoAgentError
from orchestra.i18n import t
from orchestra.providers.base import TaskResult
from orchestra.providers.registry import PROVIDER_TYPES

#: Failure kinds whose hint needs at most the agent's label and config section.
_RESULT_HINTS: dict[str, str] = {
    "quota": "hint_quota",
    "timeout": "hint_timeout",
    "denied": "hint_denied",
    "policy": "hint_policy",
    "invalid-output": "hint_invalid_output",
}


def for_result(result: TaskResult) -> str | None:
    """A hint for a failed agent run, or None when there is nothing useful to add."""
    if result.ok or result.error is None:
        return None
    kind = PROVIDER_TYPES.get(result.provider)
    label = kind.label if kind else result.provider
    if result.error == "auth":
        if kind is not None and kind.login_hint:
            return t("hint_auth", label=label, login=kind.login_hint)
        return t("hint_auth_generic", label=label)
    key = _RESULT_HINTS.get(result.error)
    if key is None:
        return None
    return t(key, label=label, section=result.provider.replace("-", "_"))


def for_error(exc: BaseException) -> str | None:
    """A hint for an error that stopped a command."""
    if isinstance(exc, ExecutableNotFoundError):
        kind = next((p for p in PROVIDER_TYPES.values() if p.binary == exc.name), None)
        if kind is not None and kind.install_hint:
            return t("hint_missing_binary", label=kind.label, install=kind.install_hint)
        return t("hint_missing_binary_generic", name=exc.name)
    if isinstance(exc, ConfigError):
        return t("hint_config")
    if isinstance(exc, NoAgentError):
        return t("hint_parked") if exc.parked else t("hint_no_agent")
    return None
