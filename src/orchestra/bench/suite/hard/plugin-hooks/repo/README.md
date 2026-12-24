# hookbus

A plugin hook bus supporting dependency ordering, dynamic registration/unregistration during dispatch, one-shot hooks, error isolation, and waterfall pipelines.

## Public API

* `HookError(Exception)` — base exception.
* `CycleError(HookError)` — raised when `before`/`after` constraints form a dependency cycle.
* `PluginSpec(name, hook, fn, priority=0, before=(), after=(), once=False)`.
* `HookResult(name: str, ok: bool, value: Any = None, error: Exception | None = None)`.
* `HookRegistry()`:
  * `register(spec: PluginSpec) -> None` (duplicate `name` on the same `hook` raises `HookError`)
  * `unregister(hook: str, name: str) -> bool` (returns `True` if removed, `False` if not registered)
  * `resolve(hook: str) -> list[PluginSpec]` (returns plugins in execution order; raises `CycleError` on cycles)
* `HookBus(registry: HookRegistry | None = None)`:
  * `register(spec: PluginSpec) -> None`
  * `unregister(hook: str, name: str) -> bool`
  * `emit(hook: str, *args, **kwargs) -> list[HookResult]`
  * `waterfall(hook: str, value: Any, *args, **kwargs) -> tuple[Any, list[HookResult]]`

## Ordering Rules

Within a single `hook`, `resolve(hook)` produces a deterministic execution order:

1. Each `before=("other",)` adds a directed edge `spec -> other`. Each `after=("other",)` adds a directed edge `other -> spec`.
2. References to plugin names that are **not** currently registered for that `hook` are silently ignored.
3. Self-dependencies (`before` or `after` naming itself) or multi-node cycles raise `CycleError`.
4. Among all plugins whose dependencies are currently satisfied (in-degree 0), pick the next one using a min-heap keyed by `(priority, registration_seq)` where `registration_seq` is the strictly increasing sequence assigned when `register()` was called (lower `priority` runs first; ties favor earlier registration).

## Dispatch & Mutation Rules

1. At the start of `emit()` or `waterfall()`, take a **snapshot** of the resolved execution plan for that dispatch.
2. **Unregister during dispatch**: if `unregister(hook, name)` is called while a dispatch is running, any plugin instance (by exact `(hook, name, registration_seq)`) removed **before** its turn must be **skipped** in that active dispatch (no `HookResult` emitted for it).
3. **Register during dispatch**: a plugin registered **after** a dispatch starts must **not** run during that already-active dispatch (it will run on future dispatches). Note: if plugin `A` is unregistered and a *new* plugin with the same name `A` is registered during dispatch, the old `A` is skipped and the new `A` does not run in the active dispatch.
4. **One-shot hooks (`once=True`)**: unregister a `once` plugin **immediately before** calling its function, so that if it raises an exception or triggers a re-entrant dispatch of the same hook, it is **never** invoked twice.
5. **Re-entrant dispatches**: calling `emit()` or `waterfall()` from inside a hook callback works cleanly with its own independent snapshot and plan, while respecting the live registry (including unregistrations made in either the inner or outer dispatch).

## Error Isolation & Waterfall Rules

1. If a plugin raises a subclass of `Exception`:
   * Catch it and record `HookResult(name=spec.name, ok=False, value=None, error=exc)`.
   * Continue executing all remaining plugins in the active dispatch.
2. Non-`Exception` subclasses of `BaseException` (such as `KeyboardInterrupt` or `SystemExit`) must **not** be swallowed — let them propagate immediately.
3. `waterfall(hook, value, *args, **kwargs)`:
   * Passes the current value as the first argument to each plugin: `spec.fn(current, *args, **kwargs)`.
   * When a plugin succeeds, its return value (including an explicit `None`!) becomes the new `current` value for the next plugin.
   * When a plugin raises an `Exception`, record `HookResult(ok=False, error=exc)` and keep the **previous** valid `current` value for the next plugin.
   * Returns `(final_value, results)`.
