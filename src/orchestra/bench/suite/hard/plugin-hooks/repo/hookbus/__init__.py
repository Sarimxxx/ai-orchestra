"""Plugin hook bus with dependency ordering and error isolation. See README.md."""

from hookbus.dispatch import HookResult
from hookbus.errors import CycleError, HookError
from hookbus.registry import HookRegistry, sort_by_priority
from hookbus.runner import HookBus
from hookbus.spec import PluginSpec

__all__ = [
    "CycleError",
    "HookBus",
    "HookError",
    "HookRegistry",
    "HookResult",
    "PluginSpec",
    "sort_by_priority",
]
