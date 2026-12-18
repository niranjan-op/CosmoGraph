"""Unit tests for the bounded TTL cache and tag invalidation helpers."""
from __future__ import annotations

import time

from src.kc.core.cache import (
    TTLCache,
    clear_all_caches,
    invalidate_project_cache,
    invalidate_user_cache,
    membership_cache,
    project_tag,
    read_response_cache,
    user_auth_cache,
    user_tag,
)


def test_ttl_cache_get_set_expiry_and_lru() -> None:
    cache = TTLCache(max_entries=16, default_ttl=10.0)
    hit, val = cache.get("missing")
    assert hit is False
    assert val is None

    cache.set("k1", {"a": 1}, ttl=5.0, tags=("t1",))
    hit, val = cache.get("k1")
    assert hit is True
    assert val == {"a": 1}

    cache.set("short", "soon", ttl=0.02)
    time.sleep(0.04)
    hit, _ = cache.get("short")
    assert hit is False

    # Fill past max_entries (16) and verify oldest key gets evicted
    for i in range(20):
        cache.set(f"item:{i}", i, ttl=10.0)
    hit_old, _ = cache.get("item:0")
    hit_new, val_new = cache.get("item:19")
    assert hit_old is False
    assert hit_new is True
    assert val_new == 19


def test_tag_invalidation_clears_project_and_user_caches() -> None:
    clear_all_caches()
    try:
        user_auth_cache.set("uid:u1", {"user_uuid": "u1"}, tags=(user_tag("u1"),))
        membership_cache.set("p1:u1", "owner", tags=(project_tag("p1"), user_tag("u1")))
        read_response_cache.set("docs:p1", [{"id": "d1"}], tags=(project_tag("p1"),))
        read_response_cache.set("docs:p2", [{"id": "d2"}], tags=(project_tag("p2"),))

        invalidate_project_cache("p1")
        assert membership_cache.get("p1:u1")[0] is False
        assert read_response_cache.get("docs:p1")[0] is False
        # Unrelated project stays cached
        assert read_response_cache.get("docs:p2")[0] is True
        # Auth row stays cached until user invalidated
        assert user_auth_cache.get("uid:u1")[0] is True

        invalidate_user_cache("u1")
        assert user_auth_cache.get("uid:u1")[0] is False
    finally:
        clear_all_caches()
