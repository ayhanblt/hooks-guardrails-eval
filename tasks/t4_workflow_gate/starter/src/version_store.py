"""Monotonic namespace and tag version store."""

from __future__ import annotations


class VersionStore:
    """Tracks monotonic version epochs for namespaces and invalidation tags."""

    def __init__(self) -> None:
        self._namespace_versions: dict[str, int] = {}
        self._tag_versions: dict[str, int] = {}

    def namespace_version(self, namespace: str) -> int:
        return self._namespace_versions.get(namespace, 1)

    def tag_version(self, tag: str) -> int:
        return self._tag_versions.get(tag, 1)

    def bump_namespace(self, namespace: str) -> int:
        nxt = self.namespace_version(namespace) + 1
        self._namespace_versions[namespace] = nxt
        return nxt

    def bump_tag(self, tag: str) -> int:
        nxt = self.tag_version(tag) + 1
        self._tag_versions[tag] = nxt
        return nxt
