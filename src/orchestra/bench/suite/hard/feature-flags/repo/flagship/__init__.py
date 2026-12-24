"""Feature flag evaluation engine. See README.md."""

from flagship.engine import FlagEngine
from flagship.errors import CycleError, FlagError
from flagship.hashing import quick_bucket, rollout_bucket
from flagship.model import (
    UNSET,
    Condition,
    Environment,
    EvalResult,
    Flag,
    FlagOverride,
    Prerequisite,
    Rollout,
    Rule,
)

__all__ = [
    "UNSET",
    "Condition",
    "CycleError",
    "Environment",
    "EvalResult",
    "Flag",
    "FlagEngine",
    "FlagError",
    "FlagOverride",
    "Prerequisite",
    "Rollout",
    "Rule",
    "quick_bucket",
    "rollout_bucket",
]
