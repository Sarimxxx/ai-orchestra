import copy

from settingslib import deep_merge, load_layers


def test_inputs_are_not_modified():
    base = {"db": {"host": "a", "opts": {"x": 1}}, "tags": [1]}
    override = {"db": {"opts": {"y": 2}}, "tags": [2]}
    snapshot = (copy.deepcopy(base), copy.deepcopy(override))
    result = deep_merge(base, override)
    assert (base, override) == snapshot
    result["db"]["opts"]["z"] = 3
    result["tags"].append(9)
    assert (base, override) == snapshot


def test_result_shares_nothing_with_base():
    base = {"keep": {"inner": [1]}}
    result = deep_merge(base, {})
    result["keep"]["inner"].append(2)
    assert base == {"keep": {"inner": [1]}}


def test_nested_merge():
    base = {"db": {"host": "a", "port": 1}, "x": 1}
    assert deep_merge(base, {"db": {"port": 2}}) == {"db": {"host": "a", "port": 2}, "x": 1}


def test_lists_and_types_are_replaced():
    assert deep_merge({"a": [1, 2]}, {"a": [3]}) == {"a": [3]}
    assert deep_merge({"a": 1}, {"a": {"b": 1}}) == {"a": {"b": 1}}
    assert deep_merge({"a": {"b": 1}}, {"a": 5}) == {"a": 5}


def test_none_deletes():
    base = {"a": 1, "b": {"c": 1, "d": 2}}
    assert deep_merge(base, {"a": None, "b": {"c": None}}) == {"b": {"d": 2}}
    assert deep_merge(base, {"missing": None}) == base


def test_load_layers():
    first = {"a": {"b": 1}}
    result = load_layers(first, {"a": {"c": 2}}, {"a": {"b": None}})
    assert result == {"a": {"c": 2}}
    assert first == {"a": {"b": 1}}
    assert load_layers() == {}
