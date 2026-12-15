from collections.abc import Sequence

from pager.core import page_count, paginate


def render_page(items: Sequence[object], page: int, size: int) -> str:
    if not items:
        return "no items"
    rows = paginate(items, page, size)
    total = page_count(len(items), size)
    return "\n".join([*map(str, rows), f"page {page} of {total}"])
