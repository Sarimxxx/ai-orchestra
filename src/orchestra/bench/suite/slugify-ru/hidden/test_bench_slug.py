import pytest

from textutil.slug import slugify


@pytest.mark.parametrize(
    ("text", "slug"),
    [
        ("Привет, мир!", "privet-mir"),
        ("Ёжик в тумане", "ezhik-v-tumane"),
        ("Объём  подъезда", "obem-podezda"),
        ("Щука", "shchuka"),
        ("Мой край", "moi-krai"),
        ("Hello World", "hello-world"),
        ("  --Python 3.14--  ", "python-3-14"),
        ("---", ""),
    ],
)
def test_slugify(text, slug):
    assert slugify(text) == slug


def test_cut_at_word_boundary():
    assert slugify("один два три", 8) == "odin-dva"
    assert slugify("один два три", 7) == "odin"
    assert slugify("абвгдежзик", 4) == "abvg"
    assert not slugify("один два", 5).endswith("-")
