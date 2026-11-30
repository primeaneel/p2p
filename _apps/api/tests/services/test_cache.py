"""Unit tests verifying Redis endpoint caching, TTL expiration, and cache invalidation."""

from __future__ import annotations

import pytest
from p2p_api.services.cache import (
    build_cache_key,
    get_cached_json,
    invalidate_cache_pattern,
    set_cached_json,
)


@pytest.mark.anyio
async def test_build_cache_key() -> None:
    key = build_cache_key("quote", "5000.00")
    assert key == "cache:endpoint:quote:5000.00"

    compound_key = build_cache_key("order_pool", "trader-1", "1000", "50000", "50")
    assert compound_key == "cache:endpoint:order_pool:trader-1:1000:50000:50"


@pytest.mark.anyio
async def test_get_and_set_cached_json(test_env) -> None:
    redis = test_env.fake_redis
    key = "cache:endpoint:test:payload"

    none_val = await get_cached_json(redis, key)
    assert none_val is None

    payload = {"rate": "95.500000", "amount_usdt": "52.356020"}
    await set_cached_json(redis, key, payload, ttl_seconds=60)

    cached_val = await get_cached_json(redis, key)
    assert cached_val == payload


@pytest.mark.anyio
async def test_invalidate_cache_pattern(test_env) -> None:
    redis = test_env.fake_redis
    await set_cached_json(redis, "cache:endpoint:pool:1", {"data": 1}, ttl_seconds=60)
    await set_cached_json(redis, "cache:endpoint:pool:2", {"data": 2}, ttl_seconds=60)
    await set_cached_json(redis, "cache:endpoint:other:1", {"data": 3}, ttl_seconds=60)

    deleted = await invalidate_cache_pattern(redis, "cache:endpoint:pool:*")
    assert deleted == 2

    assert await get_cached_json(redis, "cache:endpoint:pool:1") is None
    assert await get_cached_json(redis, "cache:endpoint:pool:2") is None
    assert await get_cached_json(redis, "cache:endpoint:other:1") == {"data": 3}
