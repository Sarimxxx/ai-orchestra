import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any


class LRUCache:
    def __init__(
        self,
        maxsize: int,
        ttl: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if maxsize < 1:
            raise ValueError("maxsize must be at least 1")
        if ttl is not None and ttl <= 0:
            raise ValueError("ttl must be positive")
        self.maxsize = maxsize
        self.ttl = ttl
        self.clock = clock
        self._data: OrderedDict[Any, tuple[Any, float]] = OrderedDict()

    def _expired(self, stamp: float) -> bool:
        return self.ttl is not None and self.clock() - stamp >= self.ttl

    def _purge(self) -> None:
        for key in [k for k, (_v, stamp) in self._data.items() if self._expired(stamp)]:
            del self._data[key]

    def get(self, key: Any, default: Any = None) -> Any:
        item = self._data.get(key)
        if item is None:
            return default
        if self._expired(item[1]):
            del self._data[key]
            return default
        self._data.move_to_end(key)
        return item[0]

    def put(self, key: Any, value: Any) -> None:
        self._data[key] = (value, self.clock())
        self._data.move_to_end(key)
        if len(self._data) > self.maxsize:
            self._purge()
        while len(self._data) > self.maxsize:
            self._data.popitem(last=False)

    def __contains__(self, key: Any) -> bool:
        item = self._data.get(key)
        if item is None:
            return False
        if self._expired(item[1]):
            del self._data[key]
            return False
        return True

    def __len__(self) -> int:
        self._purge()
        return len(self._data)
