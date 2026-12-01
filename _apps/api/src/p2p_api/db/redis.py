"""Async Redis client, distributed locks (SET NX PX), and system flags."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from functools import lru_cache
from uuid import uuid4

from redis.asyncio import Redis

from p2p_api.core.config import get_settings

MAINTENANCE_MODE_KEY = "system:maintenance_mode"
CIRCUIT_BREAKER_KEY = "system:circuit_breaker:active"

_RELEASE_LOCK_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


@lru_cache(maxsize=1)
def get_redis_client() -> Redis:
    """Return cached async Redis client."""
    settings = get_settings()
    return Redis.from_url(settings.redis_url, decode_responses=True)


async def is_maintenance_mode(redis_client: Redis) -> bool:
    """Check global maintenance mode flag (system:maintenance_mode == '1')."""
    value = await redis_client.get(MAINTENANCE_MODE_KEY)
    return value == "1"


async def is_circuit_breaker_active(redis_client: Redis) -> bool:
    """Check if financial circuit breaker is active (system:circuit_breaker:active == '1')."""
    value = await redis_client.get(CIRCUIT_BREAKER_KEY)
    return value == "1"


async def set_circuit_breaker(redis_client: Redis, *, active: bool) -> None:
    """Set or clear financial circuit breaker flag."""
    if active:
        await redis_client.set(CIRCUIT_BREAKER_KEY, "1")
    else:
        await redis_client.delete(CIRCUIT_BREAKER_KEY)


@asynccontextmanager
async def redis_distributed_lock(
    redis_client: Redis,
    key: str,
    ttl_ms: int = 10_000,
) -> AsyncGenerator[bool]:
    """Acquire an atomic Redis SET NX PX lock and safely release only if owned."""
    token = str(uuid4())
    acquired = bool(await redis_client.set(key, token, nx=True, px=ttl_ms))
    try:
        yield acquired
    finally:
        if acquired:
            await redis_client.eval(_RELEASE_LOCK_LUA, 1, key, token)
