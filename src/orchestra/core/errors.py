"""Exception hierarchy. Every error raised on purpose by ai-orchestra derives from
:class:`OrchestraError`, so callers can catch one type at the CLI boundary."""

from __future__ import annotations

from collections.abc import Sequence


class OrchestraError(Exception):
    """Base class for all ai-orchestra errors."""


class ConfigError(OrchestraError):
    """A configuration file is unreadable or invalid."""


class ExecutableNotFoundError(OrchestraError):
    """A provider CLI could not be located."""

    def __init__(self, name: str, tried: Sequence[str] = ()) -> None:
        self.name = name
        self.tried = tuple(tried)
        message = f"executable {name!r} not found"
        if self.tried:
            message += "; looked in: " + ", ".join(self.tried)
        super().__init__(message)


class UnsafeExecutableError(OrchestraError):
    """Refused to launch a target, e.g. a .cmd/.bat shim that would run through cmd.exe."""


class DiffTooLargeError(OrchestraError):
    """The change is too big to be reviewed in one piece."""


class ProcessSpawnError(OrchestraError):
    """The operating system failed to start or supervise a child process."""


class NoAgentError(OrchestraError):
    """The router found no agent for a role; ``parked`` when quota left some out."""

    def __init__(self, message: str, *, parked: bool = False) -> None:
        self.parked = parked
        super().__init__(message)
