"""Multi-tier cache engine."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.l2_store import SharedL2Store
from src.version_store import VersionStore


@dataclass
class _CacheEntry:
    value: Any
    ns_version: int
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

    def put(
        self,
        namespace: str,
        key: str,
        value: Any,
        *,
        tags: tuple[str, ...] | list[str] = (),
    ) -> None:
        ns_ver = self.versions.namespace_version(namespace)
        tag_vers = {t: self.versions.tag_version(t) for t in tags}
        entry = _CacheEntry(
            value=value,
            ns_version=ns_ver,
            tag_versions=tag_vers,
        )
        self._l1[(namespace, key)] = entry
        self._l1_ns_index.setdefault(namespace, set()).add(key)
        if self.l2 is not None:
            self.l2.set_entry(namespace, key, entry)

    def invalidate_namespace(self, namespace: str) -> int:
        keys = self._l1_ns_index.pop(namespace)
        for k in keys:
            self._l1.pop((namespace, k), None)
        return self.versions.namespace_version(namespace)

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
            return entry.value

        if self.l2 is not None:
            l2_entry = self.l2.get_entry(namespace, key)
            if l2_entry is not None:
                self._l1[(namespace, key)] = l2_entry
                self._l1_ns_index.setdefault(namespace, set()).add(key)
                return l2_entry.value

        if loader is None:
            raise KeyError((namespace, key))

        self.loader_calls += 1
        val = loader()
        self.put(namespace, key, val, tags=tags)
        return val
