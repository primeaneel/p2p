"""Exchange rate provider using httpx with Redis caching and safe fallback."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

import httpx
from p2p_domain.finance import quantize_usdt
from redis.asyncio import Redis
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)

RATE_CACHE_KEY = "rate:usdt_rub:latest"


class RateConfigProtocol(Protocol):
    """Protocol for exchange rate configuration settings."""

    @property
    def rate_provider_url(self) -> str | None: ...

    @property
    def rate_provider_timeout_seconds(self) -> float: ...

    @property
    def rate_cache_ttl_seconds(self) -> int: ...

    @property
    def default_exchange_rate(self) -> Decimal | str: ...


@dataclass(frozen=True, slots=True)
class RateConfig:
    """Explicit configuration parameters for exchange rate provider."""

    rate_provider_url: str | None = None
    rate_provider_timeout_seconds: float = 3.0
    rate_cache_ttl_seconds: int = 30
    default_exchange_rate: Decimal | str = Decimal("95.000000")


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.1, min=0.1, max=1.0),
    retry=retry_if_exception_type(httpx.HTTPError),
    reraise=True,
)
async def _fetch_rate_http(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    """Fetch JSON rate payload from external provider with exponential backoff retries."""
    response = await client.get(url)
    response.raise_for_status()
    return response.json()


class RateProvider:
    """Fetches and caches reference USDT/RUB exchange rate."""

    def __init__(
        self,
        settings: RateConfigProtocol | RateConfig,
        redis_client: Redis | None = None,
    ) -> None:
        self._settings = settings
        self._redis = redis_client

    async def get_usdt_rub_rate(self, *, force_refresh: bool = False) -> Decimal:
        """Return reference USDT/RUB exchange rate as quantized Decimal with multi-tier fallback."""
        if not force_refresh and self._redis is not None:
            try:
                cached = await self._redis.get(RATE_CACHE_KEY)
                if cached is not None:
                    try:
                        return quantize_usdt(Decimal(str(cached)))
                    except InvalidOperation:
                        logger.warning("Invalid cached exchange rate ignored")
            except Exception as exc:
                logger.warning(
                    "Redis rate cache read failed; continuing with fallback provider: %s",
                    exc,
                )

        if self._settings.rate_provider_url:
            try:
                async with httpx.AsyncClient(
                    timeout=self._settings.rate_provider_timeout_seconds
                ) as client:
                    data = await _fetch_rate_http(
                        client, self._settings.rate_provider_url
                    )
                    raw_rate = str(data["rate"])
                    rate = quantize_usdt(Decimal(raw_rate))
                    if rate > Decimal("0") and self._redis is not None:
                        try:
                            await self._redis.set(
                                RATE_CACHE_KEY,
                                str(rate),
                                ex=self._settings.rate_cache_ttl_seconds,
                            )
                        except Exception as exc:
                            logger.warning(
                                "Failed to cache rate in Redis; returning fetched rate anyway: %s",
                                exc,
                            )
                    return rate
            except Exception as exc:
                logger.warning(
                    "External rate provider failed, falling back to default rate",
                    extra={"extra_fields": {"error": str(exc)}},
                )

        return quantize_usdt(Decimal(str(self._settings.default_exchange_rate)))
