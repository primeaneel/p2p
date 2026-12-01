"""Redis-backed sliding window rate limiter for endpoint and credential brute-force protection."""

from __future__ import annotations

import logging
import time
from uuid import uuid4

from fastapi import Request
from p2p_domain.exceptions import RateLimitExceededError
from redis.asyncio import Redis

from p2p_api.api.deps import RedisDep, SettingsDep

logger = logging.getLogger(__name__)


def get_client_ip(request: Request) -> str:
    """Extract client IP from request state or reverse-proxy headers."""
    if hasattr(request.state, "client_ip") and request.state.client_ip:
        return str(request.state.client_ip)
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            return parts[0]
    real_ip = request.headers.get("X-Real-IP")
    if real_ip and real_ip.strip():
        return real_ip.strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class RateLimiter:
    """Sliding-window rate limiter evaluated against Redis sorted sets."""

    def __init__(
        self,
        redis_client: Redis,
        *,
        action: str,
        max_requests: int,
        window_seconds: int = 60,
    ) -> None:
        self._redis = redis_client
        self._action = action
        self._max_requests = max_requests
        self._window_seconds = window_seconds

    async def check(self, identifier: str) -> None:
        """Check rate limit for identifier; raise RateLimitExceededError on threshold breach."""
        key = f"ratelimit:{self._action}:{identifier}"
        now = time.time()
        clear_before = now - self._window_seconds
        member = f"{now}:{uuid4().hex[:8]}"

        try:
            pipeline = self._redis.pipeline()
            pipeline.zremrangebyscore(key, 0, clear_before)
            pipeline.zcard(key)
            results = await pipeline.execute()
            current_requests = int(results[1])

            if current_requests >= self._max_requests:
                logger.warning(
                    "Rate limit exceeded for action '%s' by '%s' (current: %d, limit: %d)",
                    self._action,
                    identifier,
                    current_requests,
                    self._max_requests,
                )
                raise RateLimitExceededError(
                    f"Too many requests for {self._action}. Please retry after {self._window_seconds} seconds."
                )

            pipeline2 = self._redis.pipeline()
            pipeline2.zadd(key, {member: now})
            pipeline2.expire(key, int(self._window_seconds))
            await pipeline2.execute()
        except RateLimitExceededError:
            raise
        except Exception as exc:
            logger.warning("Rate limiter Redis check failed; failing open: %s", exc)


async def check_login_rate_limit(
    request: Request,
    redis_client: RedisDep,
    settings: SettingsDep,
) -> None:
    """Rate limit dependency for username/password authentication."""
    if not settings.rate_limit_enabled:
        return
    ip = get_client_ip(request)
    limiter = RateLimiter(
        redis_client,
        action="login",
        max_requests=settings.rate_limit_login_per_minute,
        window_seconds=60,
    )
    await limiter.check(ip)


async def check_telegram_auth_rate_limit(
    request: Request,
    redis_client: RedisDep,
    settings: SettingsDep,
) -> None:
    """Rate limit dependency for Telegram WebApp/OAuth logins."""
    if not settings.rate_limit_enabled:
        return
    ip = get_client_ip(request)
    limiter = RateLimiter(
        redis_client,
        action="telegram_auth",
        max_requests=settings.rate_limit_login_per_minute,
        window_seconds=60,
    )
    await limiter.check(ip)


async def check_2fa_rate_limit(
    request: Request,
    redis_client: RedisDep,
    settings: SettingsDep,
) -> None:
    """Rate limit dependency for TOTP 2FA verification attempts."""
    if not settings.rate_limit_enabled:
        return
    ip = get_client_ip(request)
    limiter = RateLimiter(
        redis_client,
        action="2fa_verify",
        max_requests=settings.rate_limit_2fa_per_minute,
        window_seconds=60,
    )
    await limiter.check(ip)


async def check_order_create_rate_limit(
    request: Request,
    redis_client: RedisDep,
    settings: SettingsDep,
) -> None:
    """Rate limit dependency for new order creation."""
    if not settings.rate_limit_enabled:
        return
    ip = get_client_ip(request)
    limiter = RateLimiter(
        redis_client,
        action="order_create",
        max_requests=settings.rate_limit_order_create_per_minute,
        window_seconds=60,
    )
    await limiter.check(ip)
