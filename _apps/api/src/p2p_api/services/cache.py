"""Redis response cache helpers and decorators for read-heavy and rate endpoints."""

from __future__ import annotations

import json
from typing import Any, TypeVar

from fastapi.encoders import jsonable_encoder
from redis.asyncio import Redis

T = TypeVar("T")


def build_cache_key(prefix: str, *parts: Any) -> str:
    """Build a deterministic colon-separated Redis cache key."""
    normalized_parts = [str(p).strip() for p in parts if p is not None]
    return f"cache:endpoint:{prefix}:{':'.join(normalized_parts)}"


async def get_cached_json(redis_client: Redis, key: str) -> Any | None:
    """Fetch and decode cached JSON value from Redis."""
    try:
        raw = await redis_client.get(key)
        if raw is None:
            return None
        text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        return json.loads(text)
    except Exception:
        return None


async def set_cached_json(
    redis_client: Redis,
    key: str,
    value: Any,
    *,
    ttl_seconds: int,
) -> None:
    """Serialize and store JSON value with TTL expiration in Redis."""
    try:
        encoded = jsonable_encoder(value)
        serialized = json.dumps(encoded, separators=(",", ":"))
        await redis_client.set(key, serialized, ex=ttl_seconds)
    except Exception:
        pass


async def invalidate_cache_pattern(redis_client: Redis, pattern: str) -> int:
    """Delete all cache keys matching the given glob pattern."""
    deleted_count = 0
    try:
        cursor: int = 0
        while True:
            cursor, keys = await redis_client.scan(
                cursor=cursor, match=pattern, count=100
            )
            if keys:
                await redis_client.delete(*keys)
                deleted_count += len(keys)
            if cursor == 0:
                break
    except Exception:
        pass
    return deleted_count
