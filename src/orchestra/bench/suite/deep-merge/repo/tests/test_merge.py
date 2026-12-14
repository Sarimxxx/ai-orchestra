from settingslib import deep_merge


def test_flat_override():
    assert deep_merge({"a": 1}, {"b": 2}) == {"a": 1, "b": 2}
