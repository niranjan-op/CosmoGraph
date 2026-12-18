"""Lightweight bounded in-process TTL cache with tag-based invalidation.

Designed to eliminate redundant high-latency remote Postgres roundtrips on hot read
paths (user auth lookup, project membership verification, and read-only GET responses)
while staying strictly consistent via automatic tag invalidation on every write.
"""
from __future__ import annotations

import copy
import threading
import time
from collections import OrderedDict
from typing import Any


class TTLCache:
    """Thread-safe LRU + TTL cache supporting O(k) tag-based invalidation."""

    def __init__(self, *, max_entries: int = 1024, default_ttl: float = 30.0) -> None:
        self._max_entries = max(16, int(max_entries))
        self._default_ttl = float(default_ttl)
        self._lock = threading.Lock()
        # key -> (expires_at_monotonic, value, tags_frozenset)
        self._store: OrderedDict[str, tuple[float, Any, frozenset[str]]] = OrderedDict()
        # tag -> set of keys
        self._tags: dict[str, set[str]] = {}

    def get(self, key: str, *, deep_copy: bool = False) -> tuple[bool, Any]:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return False, None
            expires_at, val, tags = entry
            if now >= expires_at:
                self._evict_key_locked(key, tags)
                return False, None
            self._store.move_to_end(key)
            return True, (copy.deepcopy(val) if deep_copy else val)

    def set(
        self,
        key: str,
        value: Any,
        *,
        ttl: float | None = None,
        tags: set[str] | frozenset[str] | tuple[str, ...] | list[str] = (),
        deep_copy: bool = False,
    ) -> None:
        eff_ttl = self._default_ttl if ttl is None else float(ttl)
        if eff_ttl <= 0:
            self.delete(key)
            return
        tag_set = frozenset(t for t in tags if t)
        expires_at = time.monotonic() + eff_ttl
        stored_val = copy.deepcopy(value) if deep_copy else value
        with self._lock:
            existing = self._store.get(key)
            if existing is not None:
                self._evict_key_locked(key, existing[2])
            self._store[key] = (expires_at, stored_val, tag_set)
            for tag in tag_set:
                self._tags.setdefault(tag, set()).add(key)
            while len(self._store) > self._max_entries:
                oldest_key, (_, _, oldest_tags) = self._store.popitem(last=False)
                self._unlink_tags_locked(oldest_key, oldest_tags)

    def delete(self, key: str) -> None:
        with self._lock:
            existing = self._store.get(key)
            if existing is not None:
                self._evict_key_locked(key, existing[2])

    def invalidate_tag(self, tag: str) -> int:
        if not tag:
            return 0
        with self._lock:
            keys = list(self._tags.pop(tag, ()))
            removed = 0
            for k in keys:
                existing = self._store.get(k)
                if existing is not None:
                    self._evict_key_locked(k, existing[2])
                    removed += 1
            return removed

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._tags.clear()

    def _unlink_tags_locked(self, key: str, tags: frozenset[str]) -> None:
        for tag in tags:
            bucket = self._tags.get(tag)
            if bucket is not None:
                bucket.discard(key)
                if not bucket:
                    self._tags.pop(tag, None)

    def _evict_key_locked(self, key: str, tags: frozenset[str]) -> None:
        self._store.pop(key, None)
        self._unlink_tags_locked(key, tags)


# Dedicated caches with conservative TTLs:
# 1. Verified user row cache (firebase_uid -> user dict). Token signature/dev-flag is ALWAYS verified first.
user_auth_cache = TTLCache(max_entries=512, default_ttl=60.0)

# 2. Project membership role cache ((project_uuid, user_uuid) -> role str).
membership_cache = TTLCache(max_entries=2048, default_ttl=30.0)

# 3. Read-only GET endpoint response cache (invalidated immediately on any project/user write).
read_response_cache = TTLCache(max_entries=1024, default_ttl=20.0)


def project_tag(project_uuid: str) -> str:
    return f"project:{project_uuid}"


def user_tag(user_uuid: str) -> str:
    return f"user:{user_uuid}"


def invalidate_project_cache(project_uuid: str) -> None:
    """Drop all cached read responses and membership entries scoped to `project_uuid`."""
    tag = project_tag(str(project_uuid))
    read_response_cache.invalidate_tag(tag)
    membership_cache.invalidate_tag(tag)


def invalidate_user_cache(user_uuid: str) -> None:
    """Drop all cached read responses, memberships, and auth rows scoped to `user_uuid`."""
    tag = user_tag(str(user_uuid))
    read_response_cache.invalidate_tag(tag)
    membership_cache.invalidate_tag(tag)
    user_auth_cache.invalidate_tag(tag)


def clear_all_caches() -> None:
    """Reset all in-process caches (useful in tests or administrative resets)."""
    user_auth_cache.clear()
    membership_cache.clear()
    read_response_cache.clear()
