"""Bybit WebSocket V5 client for real-time USDT/RUB rate streaming into Redis cache."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import websockets
from p2p_domain.finance import quantize_usdt
from redis.asyncio import Redis
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed

from p2p_rates.provider import RATE_CACHE_KEY

logger = logging.getLogger(__name__)

DEFAULT_BYBIT_WS_URL = "wss://stream.bybit.com/v5/public/spot"
DEFAULT_BYBIT_SYMBOL = "USDTRUB"


@dataclass(frozen=True, slots=True)
class BybitStreamerConfig:
    """Configuration options for Bybit WebSocket rate streamer."""

    ws_url: str = DEFAULT_BYBIT_WS_URL
    symbol: str = DEFAULT_BYBIT_SYMBOL
    ping_interval_seconds: float = 20.0
    cache_ttl_seconds: int = 60
    reconnect_delay_seconds: float = 1.0
    max_reconnect_delay_seconds: float = 30.0


class BybitRateStreamer:
    """Connects to Bybit Public WebSocket V5, subscribes to ticker, and caches latest rate to Redis."""

    def __init__(
        self,
        redis_client: Redis,
        config: BybitStreamerConfig | None = None,
    ) -> None:
        self._redis = redis_client
        self._config = config or BybitStreamerConfig()
        self._running = False
        self._latest_rate: Decimal | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def is_running(self) -> bool:
        """Return True if background streaming task is currently active."""
        return self._running

    @property
    def latest_rate(self) -> Decimal | None:
        """Return the most recently received rate from memory."""
        return self._latest_rate

    def start(self) -> asyncio.Task[None]:
        """Start the background streaming worker task."""
        if self._task is None or self._task.done():
            self._running = True
            self._task = asyncio.create_task(
                self.run_forever(), name="bybit_ws_streamer"
            )
        return self._task

    async def stop(self) -> None:
        """Signal streamer to stop and wait for task termination."""
        self._running = False
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def run_forever(self) -> None:
        """Main loop that continuously maintains WebSocket connection and handles reconnection."""
        self._running = True
        delay = self._config.reconnect_delay_seconds
        topic = f"tickers.{self._config.symbol}"

        while self._running:
            try:
                logger.info(
                    "Connecting to Bybit WebSocket at %s for topic %s",
                    self._config.ws_url,
                    topic,
                )
                async with websockets.connect(
                    self._config.ws_url,
                    ping_interval=None,
                ) as ws:
                    delay = self._config.reconnect_delay_seconds
                    sub_payload = json.dumps({"op": "subscribe", "args": [topic]})
                    await ws.send(sub_payload)
                    logger.info("Subscribed to Bybit topic %s", topic)
                    heartbeat_task = asyncio.create_task(self._heartbeat_loop(ws))
                    try:
                        await self._message_loop(ws)
                    finally:
                        heartbeat_task.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await heartbeat_task

            except asyncio.CancelledError:
                logger.info("Bybit WebSocket rate streamer cancelled")
                self._running = False
                break
            except (ConnectionClosed, OSError, Exception) as exc:
                if not self._running:
                    break
                logger.warning(
                    "Bybit WebSocket connection lost: %s. Reconnecting in %.1fs",
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, self._config.max_reconnect_delay_seconds)

    async def _heartbeat_loop(self, ws: ClientConnection) -> None:
        """Send periodic ping frame to satisfy Bybit 30s connection timeout."""
        ping_msg = json.dumps({"op": "ping"})
        while self._running:
            await asyncio.sleep(self._config.ping_interval_seconds)
            try:
                await ws.send(ping_msg)
            except Exception:
                break

    async def _message_loop(self, ws: ClientConnection) -> None:
        """Process stream messages and write latest price updates to Redis cache."""
        async for raw_msg in ws:
            if not self._running:
                break
            try:
                msg = json.loads(raw_msg)
            except json.JSONDecodeError, TypeError:
                continue

            if msg.get("op") == "pong" or msg.get("ret_msg") == "pong":
                continue

            topic = msg.get("topic", "")
            if not topic.startswith("tickers."):
                continue

            data = msg.get("data")
            if not isinstance(data, dict):
                continue

            raw_price = data.get("lastPrice")
            if not raw_price:
                continue

            try:
                price = quantize_usdt(Decimal(str(raw_price)))
            except InvalidOperation, ValueError:
                continue

            if price <= Decimal("0"):
                continue

            self._latest_rate = price

            try:
                await self._redis.set(
                    RATE_CACHE_KEY,
                    str(price),
                    ex=self._config.cache_ttl_seconds,
                )
            except Exception as exc:
                logger.warning("Failed to store Bybit rate in Redis cache: %s", exc)
