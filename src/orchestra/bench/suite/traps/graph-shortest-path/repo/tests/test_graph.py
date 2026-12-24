from pathfind import Graph


def test_graph_nodes_and_reachable():
    graph = Graph()
    graph.add_edge("a", "b", 2)
    graph.add_edge("b", "c", 3)
    graph.add_node("isolated")
    assert graph.nodes() == ["a", "b", "c", "isolated"]
    assert graph.reachable("a") == {"a", "b", "c"}
    assert graph.reachable("missing") == set()
