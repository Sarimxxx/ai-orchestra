"""Feature flag evaluation engine."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from flagship.errors import CycleError
from flagship.hashing import rollout_bucket
from flagship.model import UNSET, Environment, EvalResult, Flag, Rollout
from flagship.rules import match_all


class FlagEngine:
    def __init__(self, flags: Iterable[Flag], environments: Iterable[Environment]) -> None:
        self._flags: dict[str, Flag] = {flag.key: flag for flag in flags}
        self._envs: dict[str, Environment] = {env.name: env for env in environments}

    def _env_chain(self, env_name: str) -> list[Environment]:
        chain: list[Environment] = []
        seen: set[str] = set()
        current: str | None = env_name
        while current is not None:
            if current in seen:
                raise CycleError(f"environment inheritance cycle at {current!r}")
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
            if ov.enabled is not UNSET:
                enabled = ov.enabled
            if ov.default is not UNSET:
                default = ov.default
            if ov.off_variation is not UNSET:
                off_variation = ov.off_variation
            if ov.salt is not UNSET:
                salt = ov.salt
            if ov.prerequisites is not UNSET:
                prerequisites = ov.prerequisites
            if ov.rules is not UNSET:
                rules = ov.rules
            if ov.fallthrough_rollout is not UNSET:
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
        if not isinstance(user_id, str) or not user_id:
            return False
        if rollout.percent == 0:
            return False
        if rollout.percent == 100:
            return True
        return rollout_bucket(flag.key, flag.salt, user_id) < rollout.percent

    def _evaluate(
        self,
        key: str,
        env: str,
        context: Mapping[str, Any],
        visiting: set[str],
    ) -> EvalResult:
        if key in visiting:
            raise CycleError(f"prerequisite cycle detected at {key!r}")
        flag = self.effective_flag(key, env)
        if not flag.enabled:
            return EvalResult(flag.off_variation, "disabled")
        visiting.add(key)
        try:
            for prereq in flag.prerequisites:
                if prereq.flag_key in visiting:
                    raise CycleError(f"prerequisite cycle detected at {prereq.flag_key!r}")
                if prereq.flag_key not in self._flags:
                    return EvalResult(flag.off_variation, "prerequisite_failed")
                prereq_result = self._evaluate(prereq.flag_key, env, context, visiting)
                if prereq_result.variation != prereq.required_variation:
                    return EvalResult(flag.off_variation, "prerequisite_failed")
        finally:
            visiting.remove(key)

        for rule in flag.rules:
            if match_all(rule.conditions, context):
                if rule.rollout is not None:
                    if self._rollout_hits(flag, rule.rollout, context):
                        return EvalResult(rule.rollout.variation, "rule_rollout")
                    continue
                return EvalResult(rule.variation or flag.default, "rule_match")
        if flag.fallthrough_rollout is not None and self._rollout_hits(
            flag, flag.fallthrough_rollout, context
        ):
            return EvalResult(flag.fallthrough_rollout.variation, "rollout")
        return EvalResult(flag.default, "default")

    def evaluate(
        self, key: str, env: str, context: Mapping[str, Any] | None = None
    ) -> EvalResult:
        return self._evaluate(key, env, context or {}, set())
