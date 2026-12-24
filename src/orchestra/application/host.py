"""Start-up of a long-lived host (the window in phase E, the MCP server in phase F)."""

from __future__ import annotations

from orchestra.core import owner


def become_host() -> None:
    """Call once when the host process starts, before any run.

    Its runs are then marked as owned by a host: ``orchestra cancel`` from a terminal
    asks such a run to stop (the host's engine stops it within a second) and never
    kills the host, which would also end its other runs and its connection to the user
    or the MCP client. The host stops a run itself through
    :func:`orchestra.application.monitoring.request_cancel`."""
    owner.become_host()
