# pathfind

Directed weighted graph and shortest-path helpers.

## Graph

* `Graph()`: directed graph with float edge weights.
* `add_node(node: str)` — adds a node without edges.
* `add_edge(src: str, dst: str, weight: float)` — adds a directed edge (creating both
  endpoint nodes if absent). Multiple parallel edges between the same pair are allowed.
* `nodes() -> list[str]` — sorted list of node names.
* `neighbors(node: str) -> list[tuple[str, float]]` — outgoing `(dst, weight)` edges.
* `reachable(source: str) -> set[str]` — all nodes reachable from `source`, including
  `source` itself (empty set if `source` is not in the graph).

## Shortest path

* `NegativeCycleError(ValueError)` — raised when a negative-weight cycle is reachable
  from `source`.
* `shortest_path(graph, source, target) -> tuple[float, list[str]] | None`:
  * If `source` or `target` is not in `graph`, returns `None`.
  * Supports positive, zero, and negative edge weights.
  * If any negative-weight cycle is reachable from `source`, raises `NegativeCycleError`
    (even if the cycle does not lie on a path to `target`, or when `source == target`).
  * Negative-weight cycles that are **not** reachable from `source` are ignored.
  * Zero-weight cycles are allowed.
  * Returns `(total_cost, path)` for a minimum-weight path from `source` to `target`
    (`path[0] == source`, `path[-1] == target`, and `total_cost` equals the sum of edge
    weights along `path`), or `None` if `target` is unreachable from `source`.
