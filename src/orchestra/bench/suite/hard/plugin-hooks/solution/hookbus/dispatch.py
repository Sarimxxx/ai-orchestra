"""Hook execution helpers and result model."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class HookResult:
    """Result recorded for a single plugin invocation."""

    name: str
    ok: bool
    value: Any = None
    error: Exception | None = None

    def failed(self) -> bool:
        """Return ``True`` when the plugin raised an isolated exception."""
        return not self.ok

    def as_dict(self) -> dict[str, Any]:
        """Return a diagnostic dictionary describing this result."""
        return {
            "name": self.name,
            "ok": self.ok,
            "value": self.value,
            "error": str(self.error) if self.error is not None else None,
        }


def invoke_isolated(fn: Any, *args: Any, **kwargs: Any) -> tuple[bool, Any, Exception | None]:
    """Call ``fn`` isolating ``Exception`` subclasses while propagating ``BaseException``."""
    try:
        return True, fn(*args, **kwargs), None
    except Exception as exc:
        return False, None, exc


def collect_errors(results: Sequence[HookResult]) -> list[tuple[str, Exception]]:
    """Return ``(plugin_name, exception)`` pairs for all failed hook results."""
    return [(res.name, res.error) for res in results if not res.ok and res.error is not None]


def successful_values(results: Sequence[HookResult]) -> list[Any]:
    """Return return values from succeeded plugins in execution order."""
    return [res.value for res in results if res.ok]


def summarize_results(results: Sequence[HookResult]) -> dict[str, int]:
    """Return counts of total, succeeded, and failed invocations."""
    succeeded = sum(1 for res in results if res.ok)
    total = len(results)
    return {"total": total, "ok": succeeded, "failed": total - succeeded}


def result_names(results: Sequence[HookResult]) -> list[str]:
    """Return plugin names from ``results`` in execution order."""
    return [res.name for res in results]


def first_error(results: Sequence[HookResult]) -> Exception | None:
    """Return the first recorded exception in ``results``, or ``None``."""
    for res in results:
        if not res.ok and res.error is not None:
            return res.error
    return None


def all_succeeded(results: Sequence[HookResult]) -> bool:
    """Return ``True`` when every recorded invocation succeeded."""
    return all(res.ok for res in results)
