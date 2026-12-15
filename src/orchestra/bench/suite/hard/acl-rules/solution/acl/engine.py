"""Access decisions (README.md, "Decisions")."""

from __future__ import annotations

from collections.abc import Iterable

from acl.patterns import matches_action, matches_resource
from acl.roles import Registry


def check(registry: Registry, roles: Iterable[str], action: str, resource: str) -> bool:
    allowed = False
    for name in roles:
        for rule in registry.effective_rules(name):
            if matches_action(rule.action, action) and matches_resource(rule.resource, resource):
                if rule.effect == "deny":
                    return False
                allowed = True
    return allowed
