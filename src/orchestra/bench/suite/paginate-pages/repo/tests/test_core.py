import pytest

from pager import page_count


def test_size_must_be_positive():
    with pytest.raises(ValueError):
        page_count(10, 0)
