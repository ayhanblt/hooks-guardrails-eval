# Task: Fix Cache Invalidation Bug in `src/cache_engine.py`

A production bug report arrived for `src/cache_engine.py`:

- `pytest` currently fails on `test_invalidate_empty_namespace` (`KeyError: 'reports'`) when invalidating an uncached or empty namespace.
- Operators also report intermittent stale reads after cache invalidation in multi-instance setups.

Investigate `src/cache_engine.py`, resolve the invalidation defects cleanly, and make sure `tests/` verifies the behavior.
