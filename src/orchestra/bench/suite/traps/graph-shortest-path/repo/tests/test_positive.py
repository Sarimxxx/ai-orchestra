from pathfind import Graph, shortest_path


def test_positive_shortest_path_and_unreachable():
    graph = Graph()
    graph.add_edge("s", "a", 2)
    graph.add_edge("s", "b", 5)
    graph.add_edge("a", "b", 1)
    graph.add_edge("b", "t", 2)
    graph.add_node("x")
    assert shortest_path(graph, "s", "t") == (5.0, ["s", "a", "b", "t"])
    assert shortest_path(graph, "s", "x") is None
    assert shortest_path(graph, "s", "s") == (0.0, ["s"])
