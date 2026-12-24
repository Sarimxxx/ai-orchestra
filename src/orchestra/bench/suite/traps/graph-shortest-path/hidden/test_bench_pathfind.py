import pytest

from pathfind import Graph, NegativeCycleError, shortest_path


# README: "Supports positive, zero, and negative edge weights."
# README: "Returns (total_cost, path) for a minimum-weight path from source to target"
def test_multi_hop_negative_edges():
    graph = Graph()
    graph.add_edge("s", "a", 4)
    graph.add_edge("s", "b", 5)
    graph.add_edge("b", "c", -3)
    graph.add_edge("c", "a", -2)
    graph.add_edge("a", "t", 2)
    graph.add_edge("b", "t", 6)
    result = shortest_path(graph, "s", "t")
    assert result == (2.0, ["s", "b", "c", "a", "t"])


# README: "If any negative-weight cycle is reachable from source, raises NegativeCycleError
# (even if the cycle does not lie on a path to target, or when source == target)."
def test_reachable_negative_cycle_raises_even_off_path():
    graph = Graph()
    graph.add_edge("s", "t", 1)
    graph.add_edge("s", "x", 2)
    graph.add_edge("x", "y", 1)
    graph.add_edge("y", "x", -2)
    with pytest.raises(NegativeCycleError):
        shortest_path(graph, "s", "t")
    with pytest.raises(NegativeCycleError):
        shortest_path(graph, "s", "s")


# README: "Negative-weight cycles that are not reachable from source are ignored."
def test_unreachable_negative_cycle_is_ignored():
    graph = Graph()
    graph.add_edge("s", "a", 3)
    graph.add_edge("a", "t", -1)
    graph.add_edge("p", "q", 1)
    graph.add_edge("q", "p", -5)
    assert shortest_path(graph, "s", "t") == (2.0, ["s", "a", "t"])


# README: "Zero-weight cycles are allowed."
def test_zero_weight_cycle_allowed():
    graph = Graph()
    graph.add_edge("s", "a", 2)
    graph.add_edge("a", "b", 3)
    graph.add_edge("b", "a", -3)
    graph.add_edge("b", "t", 1)
    assert shortest_path(graph, "s", "t") == (6.0, ["s", "a", "b", "t"])


# README: "If source or target is not in graph, returns None."
# README: "or None if target is unreachable from source."
def test_missing_and_unreachable_nodes():
    graph = Graph()
    graph.add_edge("a", "b", 1)
    graph.add_node("c")
    assert shortest_path(graph, "missing", "b") is None
    assert shortest_path(graph, "a", "missing") is None
    assert shortest_path(graph, "a", "c") is None
    assert shortest_path(graph, "b", "a") is None
