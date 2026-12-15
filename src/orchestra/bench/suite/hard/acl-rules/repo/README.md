# acl

Role-based access checks.

```python
registry = Registry()
registry.add(Role("reader", [allow("read", "docs/**")]))
registry.add(Role("editor", [allow("write", "docs/*")], inherits=["reader"]))
check(registry, ["editor"], "read", "docs/a/b.md")   # True
```

## Patterns

* An action pattern is an action name or `*` for every action.
* A resource is a `/`-separated path such as `docs/guide/intro.md`.
* In a resource pattern, `*` inside a segment matches any characters except `/`, so
  `docs/*` matches `docs/a.md` but not `docs/a/b.md`, and `docs/*.md` matches
  `docs/a.md` only. A segment that is exactly `**` matches zero or more whole segments:
  `docs/**` matches `docs`, `docs/a.md` and `docs/a/b.md`.
* Any other character matches itself; matching is case-sensitive.

## Roles

A role has its own rules and may inherit from other roles. Its *effective rules* are its
own rules, then the effective rules of each inherited role in the order they are listed,
depth first; a role reached twice (diamonds, cycles) contributes its rules only once.
Inheriting from each other is allowed. A role may inherit from a role added later; an
unknown role (asked for in a check, or inherited) raises `UnknownRole` (a `KeyError`)
when it is needed.

## Decisions

`check(registry, roles, action, resource)` looks at the effective rules of all the given
roles. If any matching rule denies, the answer is `False`; otherwise, if any matching rule
allows, `True`; otherwise `False`. The order of rules does not matter.
