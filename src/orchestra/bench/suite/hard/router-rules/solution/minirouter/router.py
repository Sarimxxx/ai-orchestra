"""The router: routes in registration order."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from minirouter.errors import MethodNotAllowed, NotFound, Redirect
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

    def _matching(self, path: str) -> list[tuple[int, Route, dict[str, Any]]]:
        if "//" in path:
            return []  # README rule 1: an empty segment never matches
        found = []
        for index, route in enumerate(self.routes):
            params = route.pattern.match(path)
            if params is not None:
                found.append((index, route, params))
        return found

    @staticmethod
    def _accepts(route: Route, method: str) -> bool:
        return method in route.methods or (method == "HEAD" and "GET" in route.methods)

    def resolve(self, method: str, path: str) -> Match:
        method = method.upper()
        path, mark, query = path.partition("?")
        candidates = self._matching(path)
        if candidates:
            accepting = [c for c in candidates if self._accepts(c[1], method)]
            if not accepting:
                allowed = {m for _i, route, _p in candidates for m in route.methods}
                if "GET" in allowed:
                    allowed.add("HEAD")
                raise MethodNotAllowed(method, path, sorted(allowed))
            _index, route, params = min(accepting, key=lambda c: (c[1].pattern.rank, c[0]))
            return Match(route, params)
        if path != "/" and path.endswith("/") and self._matching(path[:-1]):
            raise Redirect(path[:-1] + mark + query)
        raise NotFound(path)
