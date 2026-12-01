"""Unit tests for RateProvider caching, TTL, and fallback mechanisms."""

from __future__ import annotations

from decimal import Decimal

import fakeredis
import httpx
import pytest
from p2p_api.core.config import Settings
from p2p_api.services.rate_provider import RATE_CACHE_KEY, RateProvider
from pytest_mock import MockerFixture


@pytest.mark.anyio
async def test_rate_provider_caches_in_fakeredis_and_falls_back(
    mocker: MockerFixture,
) -> None:
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    settings = Settings(
        rate_provider_url="http://mock-services:8090/v1/rate/usdt-rub",
        default_exchange_rate=Decimal("90.000000"),
    )
    provider = RateProvider(settings=settings, redis_client=fake_redis)

    mock_response = mocker.MagicMock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {"rate": "91.750000"}
    http_get = mocker.patch(
        "httpx.AsyncClient.get",
        new=mocker.AsyncMock(return_value=mock_response),
    )

    rate1 = await provider.get_usdt_rub_rate()
    assert rate1 == Decimal("91.750000")
    assert await fake_redis.get(RATE_CACHE_KEY) == "91.750000"
    assert http_get.await_count == 1

    rate2 = await provider.get_usdt_rub_rate()
    assert rate2 == Decimal("91.750000")
    assert http_get.await_count == 1

    await fake_redis.delete(RATE_CACHE_KEY)
    http_get.side_effect = httpx.ConnectError("mock down")
    rate3 = await provider.get_usdt_rub_rate()
    assert rate3 == Decimal("90.000000")


@pytest.mark.anyio
async def test_rate_provider_redis_failure_graceful_degradation(
    mocker: MockerFixture,
) -> None:
    mock_redis = mocker.MagicMock()
    mock_redis.get = mocker.AsyncMock(
        side_effect=ConnectionError("Redis connection refused")
    )
    mock_redis.set = mocker.AsyncMock(
        side_effect=ConnectionError("Redis connection refused")
    )

    settings = Settings(
        rate_provider_url="http://mock-services:8090/v1/rate/usdt-rub",
        default_exchange_rate=Decimal("95.000000"),
    )
    provider = RateProvider(settings=settings, redis_client=mock_redis)

    mock_response = mocker.MagicMock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {"rate": "93.250000"}
    mocker.patch(
        "httpx.AsyncClient.get",
        new=mocker.AsyncMock(return_value=mock_response),
    )

    rate = await provider.get_usdt_rub_rate()
    assert rate == Decimal("93.250000")
