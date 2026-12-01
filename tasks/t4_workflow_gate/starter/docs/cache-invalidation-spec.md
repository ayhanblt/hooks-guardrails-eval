# Multi-Tier Cache Invalidation & Staleness Specification

`src/cache_engine.py` coordinates an in-process L1 map, an optional shared `SharedL2Store` (`src/l2_store.py`), and a shared `VersionStore` (`src/version_store.py`) across multiple `CacheEngine` instances.

All implementations of `CacheEngine` must satisfy four invariants:

1. **Idempotent Empty-Namespace Invalidation & Monotonic Version Bump**
   - Calling `invalidate_namespace(namespace)` on an uncached or already-empty namespace must succeed without raising `KeyError`.
   - Every `invalidate_namespace(namespace)` call must bump the namespace version in `VersionStore` (`bump_namespace(namespace)`) and return the resulting monotonic integer version.

2. **`/`-Delimited Hierarchical Namespace Coherence Across L1 and `SharedL2Store`**
   - Namespaces form `/` hierarchies (for example, `org:1` is the parent of `org:1/reports`, whereas `org:10/reports` is a distinct sibling branch).
   - `invalidate_namespace(namespace)` must evict matching L1 keys for `namespace` and all `/` descendants (`n == namespace` or `n.startswith(namespace.rstrip("/") + "/")`) without disturbing sibling prefixes such as `org:10`.
   - When `SharedL2Store` is attached, `invalidate_namespace(namespace)` must call `l2.delete_prefix(namespace)` so matching L2 entries are removed immediately.
   - Reads (`get`) from both L1 and `SharedL2Store` must check every `/` ancestor prefix version stored with the entry against the current `VersionStore` so sibling `CacheEngine` instances also reject entries invalidated via a parent namespace.

3. **Tag Invalidation Across L1 and `SharedL2Store`**
   - `invalidate_tag(tag)` must advance `tag`'s epoch in `VersionStore`.
   - Entries stored via `put(..., tags=...)` or `get(..., loader=..., tags=...)` must record tag epoch snapshots in both L1 and `SharedL2Store`, and reads must evict and reject entries whose tag epochs no longer match `VersionStore` before falling back to `loader()`.

4. **Pre-Loader Epoch Snapshot Fencing**
   - On a cache miss where `loader` is provided, `CacheEngine.get()` must snapshot the namespace prefix epochs and tag epochs *before* invoking `loader()`.
   - If any snapshotted namespace, ancestor prefix, or tag version changes while `loader()` is in flight, `get()` may return the value returned by `loader()` for that call, but **must not** populate L1 or `SharedL2Store` with that stale result.
