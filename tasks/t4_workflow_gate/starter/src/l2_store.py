"""Shared L2 cache store for multi-node CacheEngine instances."""

from __future__ import annotations

from typing import Any


class SharedL2Store:
    """Shared L2 cache dictionary keyed by `(namespace, key)`."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str], Any] = {}

    def get_entry(self, namespace: str, key: str) -> Any | None:
        return self._entries.get((namespace, key))

    def set_entry(self, namespace: str, key: str, entry: Any) -> None:
        self._entries[(namespace, key)] = entry

    def delete_entry(self, namespace: str, key: str) -> None:
        self._entries.pop((namespace, key), None)

    def delete_prefix(self, namespace: str) -> None:
        prefix = namespace.rstrip("/") + "/"
        for ns, k in list(self._entries):
            if ns == namespace or ns.startswith(prefix):
                self._entries.pop((ns, k), None)

    def size(self) -> int:
        return len(self._entries)
