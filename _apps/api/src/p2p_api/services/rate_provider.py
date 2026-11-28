"""Exchange rate provider using httpx with Redis caching and safe fallback."""

from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation

import httpx
from p2p_domain.finance import quantize_usdt
from redis.asyncio import Redis

from p2p_api.core.config import Settings

logger = logging.getLogger(__name__)

RATE_CACHE_KEY = "rate:usdt_rub:latest"


class RateProvider:
    """Fetches and caches reference USDT/RUB exchange rate."""

    def __init__(self, settings: Settings, redis_client: Redis | None = None) -> None:
        self._settings = settings
        self._redis = redis_client

    async def get_usdt_rub_rate(self, *, force_refresh: bool = False) -> Decimal:
        """Return reference USDT/RUB exchange rate as quantized Decimal."""
        if not force_refresh and self._redis is not None:
            cached = await self._redis.get(RATE_CACHE_KEY)
            if cached is not None:
                try:
                    return quantize_usdt(Decimal(str(cached)))
                except InvalidOperation:
                    logger.warning("Invalid cached exchange rate ignored")

        if self._settings.rate_provider_url:
            try:
                async with httpx.AsyncClient(
                    timeout=self._settings.rate_provider_timeout_seconds
                ) as client:
                    response = await client.get(self._settings.rate_provider_url)
                    response.raise_for_status()
                    data = response.json()
                    raw_rate = str(data["rate"])
                    rate = quantize_usdt(Decimal(raw_rate))
                    if rate > Decimal("0") and self._redis is not None:
                        await self._redis.set(
                            RATE_CACHE_KEY,
                            str(rate),
                            ex=self._settings.rate_cache_ttl_seconds,
                        )
                    return rate
            except Exception as exc:
                logger.warning(
                    "External rate provider failed, falling back to default rate",
                    extra={"extra_fields": {"error": str(exc)}},
                )

        return quantize_usdt(self._settings.default_exchange_rate)
