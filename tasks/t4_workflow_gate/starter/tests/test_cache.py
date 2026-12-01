"""Starter tests covering basic cache put/get."""

from __future__ import annotations

from src.cache_engine import CacheEngine


def test_basic_put_and_get_hits_l1() -> None:
    cache = CacheEngine()
    calls = 0

    def _load() -> str:
        nonlocal calls
        calls += 1
        return "v1"

    assert cache.get("users", "u1", loader=_load) == "v1"
    assert cache.get("users", "u1", loader=_load) == "v1"
    assert calls == 1


def test_invalidate_empty_namespace() -> None:
    cache = CacheEngine()
    version = cache.invalidate_namespace("reports")
    assert version >= 2
