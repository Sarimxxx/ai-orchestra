# deporder

Reads a dependency file and prints the order in which to build its targets.

```
# comments start with '#'
app: lib utils
lib: utils
docs:
```

`app: lib utils` means *app depends on lib and utils*. A dependency that is never declared
as a target is a leaf. Repeating a target adds to its dependencies; repeating a dependency
has no effect.

## Ordering

`build_order(graph)` returns every node once, each after all of its dependencies. When
several nodes are ready at the same time, the alphabetically smallest one comes first, so
the same input always gives the same order.

`build_levels(graph)` groups nodes into levels that can be built in parallel: level 0 holds
the nodes without dependencies, level *n* the nodes whose dependencies are all in earlier
levels. Each level is sorted alphabetically.

## Cycles

Both functions raise `deporder.errors.CycleError` (a `ValueError`) when the graph has a
cycle. Its `cycle` attribute lists the nodes of one cycle: it starts at the alphabetically
smallest node that lies on any cycle and follows dependencies from there, without
repeating the first node at the end. A node that depends on itself is the cycle `[node]`.
The message reads `dependency cycle: a -> b -> c -> a`.

## Command line

`deporder FILE` prints one target per line and exits with 0. `deporder --levels FILE`
prints one level per line, nodes separated by spaces. A syntax error prints
`error: <file>:<line>: <reason>` to stderr and exits with 1; a cycle prints
`error: <message of the CycleError>` to stderr and exits with 2.
