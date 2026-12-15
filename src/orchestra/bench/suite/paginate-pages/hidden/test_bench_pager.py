import pytest

from pager import page_count, paginate, render_page


@pytest.mark.parametrize(
    ("total", "size", "pages"), [(0, 10, 0), (1, 1, 1), (10, 10, 1), (11, 10, 2), (25, 10, 3)]
)
def test_page_count(total, size, pages):
    assert page_count(total, size) == pages


def test_negative_size():
    with pytest.raises(ValueError):
        page_count(3, -1)


def test_pages():
    items = list(range(25))
    assert paginate(items, 1, 10) == list(range(10))
    assert paginate(items, 3, 10) == [20, 21, 22, 23, 24]
    assert paginate(items, 4, 10) == []
    assert paginate(items, 0, 10) == []
    assert paginate([], 1, 10) == []


def test_render():
    assert render_page(["a", "b", "c"], 1, 2) == "a\nb\npage 1 of 2"
    assert render_page(["a", "b", "c"], 2, 2) == "c\npage 2 of 2"
    assert render_page([], 1, 5) == "no items"
