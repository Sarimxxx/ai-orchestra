import pytest

from pathfind import Graph, NegativeCycleError, shortest_path


def test_negative_edge_relaxes_settled_node():
    graph = Graph()
    graph.add_edge("s", "a", 2)
    graph.add_edge("s", "b", 5)
    graph.add_edge("b", "a", -6)
    graph.add_edge("a", "t", 1)
    assert shortest_path(graph, "s", "t") == (0.0, ["s", "b", "a", "t"])


def test_negative_cycle_raises():
    graph = Graph()
    graph.add_edge("s", "a", 1)
    graph.add_edge("a", "b", 2)
    graph.add_edge("b", "a", -4)
    with pytest.raises(NegativeCycleError):
        shortest_path(graph, "s", "b")
