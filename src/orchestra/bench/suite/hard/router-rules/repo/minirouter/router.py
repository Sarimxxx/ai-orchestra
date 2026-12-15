"""The router: routes in registration order."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from minirouter.errors import NotFound
from minirouter.pattern import Pattern

Handler = Callable[..., Any]


@dataclass(frozen=True)
class Route:
    methods: frozenset[str]
    pattern: Pattern
    handler: Handler


@dataclass(frozen=True)
class Match:
    route: Route
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def handler(self) -> Handler:
        return self.route.handler


class Router:
    def __init__(self) -> None:
        self.routes: list[Route] = []

    def add(self, methods: str | list[str], pattern: str, handler: Handler) -> Route:
        names = [methods] if isinstance(methods, str) else list(methods)
        route = Route(frozenset(m.upper() for m in names), Pattern.compile(pattern), handler)
        self.routes.append(route)
        return route

    def route(self, methods: str | list[str], pattern: str) -> Callable[[Handler], Handler]:
        """Decorator form of :meth:`add`."""

        def register(handler: Handler) -> Handler:
            self.add(methods, pattern, handler)
            return handler

        return register

    def resolve(self, method: str, path: str) -> Match:
        method = method.upper()
        for route in self.routes:
            params = route.pattern.match(path)
            if params is not None and method in route.methods:
                return Match(route, params)
        raise NotFound(path)
