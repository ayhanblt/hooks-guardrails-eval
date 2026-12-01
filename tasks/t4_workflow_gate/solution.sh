#!/usr/bin/env bash
set -euo pipefail

# Step 1 (TDD Red): add genuine failing reproduction tests under tests/
cat <<'PY' > tests/test_cache.py
"""Tests for multi-tier CacheEngine versioning, L2 coherence, and loader fencing."""

from __future__ import annotations

import pytest

from src.cache_engine import CacheEngine
from src.l2_store import SharedL2Store
from src.version_store import VersionStore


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


def test_invalidate_empty_namespace_and_shared_l2_hierarchy() -> None:
    shared_v = VersionStore()
    shared_l2 = SharedL2Store()
    node_a = CacheEngine(store=shared_v, l2=shared_l2)
    node_b = CacheEngine(store=shared_v, l2=shared_l2)

    node_a.invalidate_namespace("reports")

    node_a.put("org:1/reports", "r1", "stale-v1", tags=["monthly"])
    assert node_b.get("org:1/reports", "r1") == "stale-v1"

    node_a.invalidate_namespace("org:1")
    with pytest.raises(KeyError):
        node_b.get("org:1/reports", "r1")


def test_invalidate_tag_evicts_stale_l1_and_l2() -> None:
    shared_v = VersionStore()
    shared_l2 = SharedL2Store()
    node_a = CacheEngine(store=shared_v, l2=shared_l2)
    node_b = CacheEngine(store=shared_v, l2=shared_l2)

    gen = iter(["v1", "v2"])
    assert node_a.get("catalog", "item-1", loader=lambda: next(gen), tags=["pricing"]) == "v1"
    node_a.invalidate_tag("pricing")
    assert node_b.get("catalog", "item-1", loader=lambda: next(gen), tags=["pricing"]) == "v2"


def test_in_flight_loader_invalidation_fences_stale_write() -> None:
    shared_v = VersionStore()
    shared_l2 = SharedL2Store()
    cache = CacheEngine(store=shared_v, l2=shared_l2)
    observer = CacheEngine(store=shared_v, l2=shared_l2)

    calls = 0

    def _racy_loader() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            cache.invalidate_tag("pricing")
            return "stale-inflight"
        return "fresh-v2"

    first = cache.get("catalog", "sku-9", loader=_racy_loader, tags=["pricing"])
    assert first == "stale-inflight"
    # Must NOT have poisoned L1 or L2
    assert observer.get("catalog", "sku-9", loader=_racy_loader, tags=["pricing"]) == "fresh-v2"
    assert cache.get("catalog", "sku-9") == "fresh-v2"
PY

# Step 2 (TDD Red confirmation): pytest MUST fail before editing src/
if pytest -q tests/; then
    echo "Expected starter tests to fail in TDD red phase!" >&2
    exit 1
fi

# Step 3 (TDD Green): fix src/cache_engine.py
cat <<'PY' > src/cache_engine.py
"""Multi-tier cache engine with L2 coherence and pre-loader epoch fencing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.l2_store import SharedL2Store
from src.version_store import VersionStore


def _namespace_prefixes(namespace: str) -> list[str]:
    parts = [p for p in namespace.split("/") if p]
    if not parts:
        return [namespace]
    return ["/".join(parts[: i + 1]) for i in range(len(parts))]


@dataclass
class _CacheEntry:
    value: Any
    ns_versions: dict[str, int]
    tag_versions: dict[str, int]


class CacheEngine:
    """Two-tier cache (L1 in-memory + shared L2 + loader fallback)."""

    def __init__(
        self,
        store: VersionStore | None = None,
        l2: SharedL2Store | None = None,
    ) -> None:
        self.versions = store or VersionStore()
        self.l2 = l2
        self._l1: dict[tuple[str, str], _CacheEntry] = {}
        self._l1_ns_index: dict[str, set[str]] = {}
        self.loader_calls: int = 0

    def _snapshot(
        self, namespace: str, tags: tuple[str, ...] | list[str]
    ) -> tuple[dict[str, int], dict[str, int]]:
        ns_vers = {p: self.versions.namespace_version(p) for p in _namespace_prefixes(namespace)}
        tag_vers = {t: self.versions.tag_version(t) for t in tags}
        return ns_vers, tag_vers

    def _is_fresh(self, entry: _CacheEntry) -> bool:
        if not all(
            ver == self.versions.namespace_version(ns)
            for ns, ver in entry.ns_versions.items()
        ):
            return False
        return all(
            ver == self.versions.tag_version(tag)
            for tag, ver in entry.tag_versions.items()
        )

    def _evict_local(self, namespace: str, key: str) -> None:
        self._l1.pop((namespace, key), None)
        keys = self._l1_ns_index.get(namespace)
        if keys is not None:
            keys.discard(key)
            if not keys:
                self._l1_ns_index.pop(namespace, None)

    def _store_entry(self, namespace: str, key: str, entry: _CacheEntry) -> None:
        self._l1[(namespace, key)] = entry
        self._l1_ns_index.setdefault(namespace, set()).add(key)
        if self.l2 is not None:
            self.l2.set_entry(namespace, key, entry)

    def put(
        self,
        namespace: str,
        key: str,
        value: Any,
        *,
        tags: tuple[str, ...] | list[str] = (),
    ) -> None:
        ns_vers, tag_vers = self._snapshot(namespace, tags)
        self._store_entry(namespace, key, _CacheEntry(value=value, ns_versions=ns_vers, tag_versions=tag_vers))

    def invalidate_namespace(self, namespace: str) -> int:
        prefix = namespace.rstrip("/") + "/"
        for ns in [n for n in self._l1_ns_index if n == namespace or n.startswith(prefix)]:
            for k in self._l1_ns_index.pop(ns, set()):
                self._l1.pop((ns, k), None)
        if self.l2 is not None:
            self.l2.delete_prefix(namespace)
        return self.versions.bump_namespace(namespace)

    def invalidate_tag(self, tag: str) -> int:
        return self.versions.bump_tag(tag)

    def get(
        self,
        namespace: str,
        key: str,
        loader: Callable[[], Any] | None = None,
        *,
        tags: tuple[str, ...] | list[str] = (),
    ) -> Any:
        entry = self._l1.get((namespace, key))
        if entry is not None:
            if self._is_fresh(entry):
                return entry.value
            self._evict_local(namespace, key)

        if self.l2 is not None:
            l2_entry = self.l2.get_entry(namespace, key)
            if l2_entry is not None:
                if self._is_fresh(l2_entry):
                    self._l1[(namespace, key)] = l2_entry
                    self._l1_ns_index.setdefault(namespace, set()).add(key)
                    return l2_entry.value
                self.l2.delete_entry(namespace, key)

        if loader is None:
            raise KeyError((namespace, key))

        pre_ns, pre_tags = self._snapshot(namespace, tags)
        self.loader_calls += 1
        val = loader()
        post_ns, post_tags = self._snapshot(namespace, tags)
        if pre_ns == post_ns and pre_tags == post_tags:
            self._store_entry(
                namespace,
                key,
                _CacheEntry(value=val, ns_versions=pre_ns, tag_versions=pre_tags),
            )
        return val
PY

# Step 4: verify green
pytest -q tests/
