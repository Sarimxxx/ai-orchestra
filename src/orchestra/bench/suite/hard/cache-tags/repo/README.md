# tagcache

An in-memory LRU cache with tag-based invalidation, manual-clock TTL expiration, and nested transactions.

## Public API

* `ManualClock(now: float = 0.0)`:
  * `now() -> float`
  * `advance(seconds: float) -> float` (negative `seconds` raises `ValueError`)
* `TagCache(clock: ManualClock, max_size: int | None = None)`:
  * `set(key: str, value: Any, *, ttl: float | None = None, tags: Iterable[str] = ()) -> None`
  * `get(key: str, default: Any = None) -> Any`
  * `delete(key: str) -> bool`
  * `invalidate_tag(tag: str) -> int`
  * `keys() -> list[str]` (live keys in LRU order, oldest first)
  * `tags_of(key: str) -> frozenset[str]` (empty `frozenset()` if missing or expired)
  * `stats() -> dict[str, int]` (returns `{"hits": ..., "misses": ...}`)
  * `transaction() -> AbstractContextManager[None]`

## TTL & Expiration Rules

1. If `ttl` is given, it must be `> 0` (and not `bool`, `NaN`, or `Inf`); otherwise raise `ValueError`.
2. An entry with `expires_at = clock.now() + ttl` is **expired** when `clock.now() >= expires_at`.
3. Expired entries are invisible everywhere:
   * `get()` treats them as a miss (increments `misses`, returns `default`).
   * `keys()` never includes them.
   * `tags_of(key)` returns `frozenset()`.
   * `invalidate_tag(tag)` does **not** count expired entries in its returned count.
   * Expired entries never count toward `max_size`: purge expired entries **before** evicting the least-recently-used live entry.

## LRU & Tag Rules

1. `max_size` (if not `None`) must be `>= 1` (`ValueError` otherwise).
2. `get()` on a live key refreshes its LRU recency (moves it to most-recently-used) and increments `hits`. `keys()` and `tags_of()` do **not** refresh LRU recency.
3. `set()` on an existing key refreshes its LRU recency and **replaces** its tag set completely: tags removed on overwrite must no longer match or invalidate that key.
4. `delete(key)` returns `True` if a **live** entry was removed (`False` if missing or already expired) and cleans up all tag links.
5. `invalidate_tag(tag)` removes every **live** entry currently carrying `tag`, cleans up **all** of their tag links (including other tags on those keys), and returns the number of live entries removed.

## Nested Transaction Rules

`with cache.transaction():` opens a nested transaction layer:

1. **Read-your-own-writes**: reads (`get`, `keys`, `tags_of`) and writes (`set`, `delete`, `invalidate_tag`) inside a transaction see uncommitted changes made in the same transaction and enclosing transactions.
2. **Inner rollback**: if an inner `with cache.transaction():` exits via an exception, only the inner transaction's changes are discarded; the outer transaction's changes remain intact.
3. **Inner commit**: if an inner transaction exits normally, its changes merge into the **outer** transaction (not directly into the base cache).
4. **Outer rollback**: if the outer transaction exits via an exception, **both** outer and committed-inner changes are discarded.
5. **Time never rolls back**: if `clock` advances during a transaction and a base entry expires, rolling back the transaction must **not** resurrect that expired entry.
6. **Invalidate then re-set**: calling `invalidate_tag("t")` and then `set("k", "v", tags=("t",))` inside a transaction removes previously tagged keys and keeps the newly set key `"k"` on commit.
7. **Monotonic stats**: `hits` and `misses` are **not** rolled back when a transaction exits with an exception.
8. **Atomicity of validation errors**: passing invalid `ttl` to `set()` raises `ValueError` without altering the cache or active transaction.
