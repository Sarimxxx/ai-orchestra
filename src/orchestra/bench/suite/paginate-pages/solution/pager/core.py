from collections.abc import Sequence
from typing import TypeVar

T = TypeVar("T")


def page_count(total: int, size: int) -> int:
    if size <= 0:
        raise ValueError("size must be positive")
    return -(-total // size)


def paginate(items: Sequence[T], page: int, size: int) -> list[T]:
    count = page_count(len(items), size)
    if page < 1 or page > count:
        return []
    start = (page - 1) * size
    return list(items[start : start + size])
