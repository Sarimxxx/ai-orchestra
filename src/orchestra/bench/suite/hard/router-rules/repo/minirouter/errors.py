from __future__ import annotations


class RoutingError(Exception):
    status = 500


class NotFound(RoutingError):
    status = 404

    def __init__(self, path: str) -> None:
        super().__init__(f"no route for {path}")
        self.path = path


class MethodNotAllowed(RoutingError):
    status = 405

    def __init__(self, method: str, path: str, allowed: list[str]) -> None:
        super().__init__(f"{method} not allowed for {path}; allowed: {', '.join(allowed)}")
        self.method = method
        self.path = path
        self.allowed = allowed


class Redirect(RoutingError):
    status = 308

    def __init__(self, location: str) -> None:
        super().__init__(f"moved to {location}")
        self.location = location
