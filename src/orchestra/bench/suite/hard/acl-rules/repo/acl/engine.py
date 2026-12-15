"""Access decisions (README.md, "Decisions")."""

from __future__ import annotations

from collections.abc import Iterable

from acl.patterns import matches_action, matches_resource
from acl.roles import Registry


def check(registry: Registry, roles: Iterable[str], action: str, resource: str) -> bool:
    for name in roles:
        for rule in registry.effective_rules(name):
            if matches_action(rule.action, action) and matches_resource(rule.resource, resource):
                return rule.effect == "allow"
    return False
