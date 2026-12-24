"""Feature flag evaluation engine."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from flagship.hashing import quick_bucket
from flagship.model import UNSET, Environment, EvalResult, Flag, Rollout
from flagship.rules import match_all


class FlagEngine:
    def __init__(self, flags: Iterable[Flag], environments: Iterable[Environment]) -> None:
        self._flags: dict[str, Flag] = {flag.key: flag for flag in flags}
        self._envs: dict[str, Environment] = {env.name: env for env in environments}

    def _env_chain(self, env_name: str) -> list[Environment]:
        chain: list[Environment] = []
        current: str | None = env_name
        seen: set[str] = set()
        while current is not None:
            if current in seen:
                raise RuntimeError(f"cycle in env chain: {current!r}")
            seen.add(current)
            env = self._envs[current]
            chain.append(env)
            current = env.parent
        chain.reverse()
        return chain

    def effective_flag(self, key: str, env: str) -> Flag:
        base = self._flags[key]
        chain = self._env_chain(env)
        enabled = base.enabled
        default = base.default
        off_variation = base.off_variation
        salt = base.salt
        prerequisites = base.prerequisites
        rules = base.rules
        fallthrough = base.fallthrough_rollout
        for item in chain:
            ov = item.overrides.get(key)
            if ov is None:
                continue
            if ov.enabled is not UNSET and ov.enabled is not None:
                enabled = ov.enabled or enabled
            if ov.default is not UNSET and ov.default:
                default = ov.default
            if ov.off_variation is not UNSET and ov.off_variation:
                off_variation = ov.off_variation
            if ov.salt is not UNSET and ov.salt:
                salt = ov.salt
            if ov.prerequisites is not UNSET and ov.prerequisites:
                prerequisites = ov.prerequisites
            if ov.rules is not UNSET and ov.rules:
                rules = ov.rules
            if ov.fallthrough_rollout is not UNSET and ov.fallthrough_rollout:
                fallthrough = ov.fallthrough_rollout
        return Flag(
            key=base.key,
            default=default,
            off_variation=off_variation,
            salt=salt,
            enabled=enabled,
            prerequisites=prerequisites,
            rules=rules,
            fallthrough_rollout=fallthrough,
        )

    def _rollout_hits(self, flag: Flag, rollout: Rollout, context: Mapping[str, Any]) -> bool:
        user_id = context.get("user_id")
        if not user_id:
            return False
        return quick_bucket(str(user_id)) < rollout.percent

    def evaluate(
        self, key: str, env: str, context: Mapping[str, Any] | None = None
    ) -> EvalResult:
        ctx = context or {}
        flag = self.effective_flag(key, env)
        if not flag.enabled:
            return EvalResult(flag.off_variation, "disabled")
        for rule in flag.rules:
            if match_all(rule.conditions, ctx):
                if rule.rollout is not None:
                    if self._rollout_hits(flag, rule.rollout, ctx):
                        return EvalResult(rule.rollout.variation, "rule_rollout")
                    return EvalResult(flag.default, "default")
                return EvalResult(rule.variation or flag.default, "rule_match")
        if flag.fallthrough_rollout is not None and self._rollout_hits(
            flag, flag.fallthrough_rollout, ctx
        ):
            return EvalResult(flag.fallthrough_rollout.variation, "rollout")
        return EvalResult(flag.default, "default")
