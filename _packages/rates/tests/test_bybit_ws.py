"""Tests for Bybit WebSocket rate streamer and Redis cache integration."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal

import fakeredis.aioredis as fake_aioredis
import pytest
from p2p_rates import (
    BybitRateStreamer,
    BybitStreamerConfig,
    RateConfig,
    RateProvider,
)
from pytest_mock import MockerFixture


class MockClientConnection:
    """Mock websocket connection providing simulated Bybit V5 stream messages."""

    def __init__(self, incoming_messages: list[str]) -> None:
        self.sent_messages: list[str] = []
        self._incoming = incoming_messages

    async def __aenter__(self) -> MockClientConnection:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    async def send(self, message: str) -> None:
        self.sent_messages.append(message)

    def __aiter__(self) -> MockClientConnection:
        self._iter = iter(self._incoming)
        return self

    async def __anext__(self) -> str:
        try:
            msg = next(self._iter)
            await asyncio.sleep(0.01)
            return msg
        except StopIteration:
            # Keep open until cancelled by streamer.stop()
            while True:
                await asyncio.sleep(0.1)


@pytest.mark.anyio
async def test_bybit_ws_streamer_and_cache_integration(mocker: MockerFixture) -> None:
    # 1. Setup in-memory Redis
    redis_client = fake_aioredis.FakeRedis(decode_responses=True)

    # 2. Prepare Bybit V5 ticker messages
    ticker_snapshot = json.dumps(
        {
            "topic": "tickers.USDTRUB",
            "type": "snapshot",
            "data": {
                "symbol": "USDTRUB",
                "lastPrice": "96.450000",
                "highPrice24h": "97.000000",
                "lowPrice24h": "95.000000",
            },
            "ts": 1672324900000,
        }
    )
    ticker_delta = json.dumps(
        {
            "topic": "tickers.USDTRUB",
            "type": "delta",
            "data": {
                "symbol": "USDTRUB",
                "lastPrice": "96.800000",
            },
            "ts": 1672324905000,
        }
    )
    mock_ws = MockClientConnection([ticker_snapshot, ticker_delta])
    mocker.patch("websockets.connect", return_value=mock_ws)

    # 3. Configure streamer and start background worker
    config = BybitStreamerConfig(
        ws_url="wss://stream.bybit.com/v5/public/spot",
        symbol="USDTRUB",
        ping_interval_seconds=0.05,
        cache_ttl_seconds=60,
    )
    streamer = BybitRateStreamer(redis_client, config)
    task = streamer.start()
    assert streamer.is_running is True

    # 4. Wait for both ticker messages to be processed
    for _ in range(50):
        if streamer.latest_rate == Decimal("96.800000"):
            break
        await asyncio.sleep(0.02)

    assert streamer.latest_rate == Decimal("96.800000")

    # Verify subscription message was sent to Bybit
    assert len(mock_ws.sent_messages) >= 1
    sub_payload = json.loads(mock_ws.sent_messages[0])
    assert sub_payload["op"] == "subscribe"
    assert sub_payload["args"] == ["tickers.USDTRUB"]

    # Verify cached in Redis
    cached_val = await redis_client.get("rate:usdt_rub:latest")
    assert cached_val == "96.800000"

    # 5. Verify RateProvider serves rate directly from Redis cache
    rate_config = RateConfig(default_exchange_rate=Decimal("90.000000"))
    provider = RateProvider(rate_config, redis_client=redis_client)

    # Two separate client queries: both read from Redis, 0 external calls
    rate1 = await provider.get_usdt_rub_rate()
    rate2 = await provider.get_usdt_rub_rate()
    assert rate1 == Decimal("96.800000")
    assert rate2 == Decimal("96.800000")

    # 6. Stop streamer cleanly
    await streamer.stop()
    assert streamer.is_running is False
    assert task.done()
    await redis_client.aclose()
