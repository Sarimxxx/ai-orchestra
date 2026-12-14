import contextlib
from collections.abc import Callable
from typing import Any

from events.errors import EmitError

Handler = Callable[[Any], None]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = {}

    def subscribe(self, event: str, handler: Handler) -> Callable[[], None]:
        self._handlers.setdefault(event, []).append(handler)
        done = False

        def unsubscribe() -> None:
            nonlocal done
            if done:
                return
            done = True
            with contextlib.suppress(ValueError, KeyError):
                self._handlers[event].remove(handler)

        return unsubscribe

    def emit(self, event: str, payload: Any = None) -> int:
        handlers = list(self._handlers.get(event, []))
        errors: list[BaseException] = []
        for handler in handlers:
            try:
                handler(payload)
            except Exception as exc:  # noqa: BLE001 - collected and re-raised
                errors.append(exc)
        if errors:
            raise EmitError(errors)
        return len(handlers)
