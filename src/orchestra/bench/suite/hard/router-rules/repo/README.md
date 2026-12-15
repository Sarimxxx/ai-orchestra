# minirouter

A tiny URL router.

```python
router = Router()
router.add("GET", "/users/{id:int}", show_user)
match = router.resolve("GET", "/users/42")
match.handler, match.params   # show_user, {"id": 42}
```

## Patterns

A pattern is a `/`-separated list of segments. A segment is either static text or
`{name}` / `{name:converter}`. Converters:

| converter | matches | value |
|---|---|---|
| `str` (default) | one non-empty segment | `str` |
| `int` | one segment of ASCII digits | `int` |
| `slug` | one segment of `a-z`, `0-9` and `-` | `str` |
| `path` | one or more segments, slashes included | `str` |

## Matching rules

1. Only the path is matched: a `?` and everything after it are ignored. An empty segment
   (`//`) never matches anything.
2. When several routes match a path, the most specific wins. Routes are compared segment
   by segment from the left; at the first position where they differ, a static segment
   beats any converter, and among converters `int` beats `slug`, `slug` beats `str` and
   `str` beats `path`. If that does not decide, the route registered first wins.
3. `path` may only be the last segment of a pattern; `add` raises `ValueError` otherwise.
4. If routes match the path but none accepts the method, `resolve` raises
   `MethodNotAllowed`; its `allowed` attribute is the sorted list of the methods those
   routes accept. A route that accepts `GET` also accepts `HEAD`, and a `HEAD` request
   resolves to it. If no route matches the path, `resolve` raises `NotFound`.
5. A path with a trailing slash that does not match any route, but would match without
   the slash, raises `Redirect` whose `location` is the path without the slash (the query
   string, if any, is kept). The path `/` itself is never redirected.
6. `add` raises `ValueError` for a pattern that does not start with `/` or uses an
   unknown converter, and for a duplicate parameter name.
