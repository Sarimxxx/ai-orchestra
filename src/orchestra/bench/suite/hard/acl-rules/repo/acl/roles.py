"""Roles and their effective rules (README.md, "Roles")."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from acl.rules import Rule


class UnknownRole(KeyError):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name

    def __str__(self) -> str:
        return f"unknown role {self.name!r}"


@dataclass(frozen=True)
class Role:
    name: str
    rules: list[Rule] = field(default_factory=list)
    inherits: list[str] = field(default_factory=list)


class Registry:
    def __init__(self, roles: Iterable[Role] = ()) -> None:
        self._roles: dict[str, Role] = {}
        for role in roles:
            self.add(role)

    def add(self, role: Role) -> None:
        if role.name in self._roles:
            raise ValueError(f"role {role.name!r} exists")
        self._roles[role.name] = role

    def get(self, name: str) -> Role:
        try:
            return self._roles[name]
        except KeyError:
            raise UnknownRole(name) from None

    def effective_rules(self, name: str) -> list[Rule]:
        role = self.get(name)
        rules = list(role.rules)
        for parent in role.inherits:
            rules.extend(self.effective_rules(parent))
        return rules

    def __contains__(self, name: object) -> bool:
        return name in self._roles
