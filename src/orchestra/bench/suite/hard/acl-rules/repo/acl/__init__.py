"""Role-based access checks. See README.md."""

from acl.engine import check
from acl.patterns import matches_action, matches_resource
from acl.roles import Registry, Role, UnknownRole
from acl.rules import Rule, allow, deny

__all__ = [
    "Registry",
    "Role",
    "Rule",
    "UnknownRole",
    "allow",
    "check",
    "deny",
    "matches_action",
    "matches_resource",
]
